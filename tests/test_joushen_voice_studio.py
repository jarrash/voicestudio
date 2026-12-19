import io
import json
import os
from pathlib import Path
import tempfile
import unittest

from joushen_voice.studio import StudioApplication, load_brand_logo
from joushen_voice.studio_store import StudioStore
from joushen_voice.zero_cost import PolicyError

class StudioTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.store = StudioStore(self.root)
        self.app = StudioApplication(self.store, "x"*32, 3923)

    def call(self, path="/api/bootstrap", payload=None, **kw):
        raw = json.dumps(payload).encode()
        env = {"HTTP_HOST":"127.0.0.1:3923", "HTTP_AUTHORIZATION":"Bearer "+"x"*32,
               "REQUEST_METHOD":"GET" if payload is None else "POST", "PATH_INFO":path,
               "CONTENT_TYPE":"application/json", "CONTENT_LENGTH":str(len(raw)), "wsgi.input":io.BytesIO(raw)}
        env.update(kw)
        headers=[]
        response=b"".join(self.app(env,lambda status,h:headers.append((status,dict(h)))))
        return headers[0][0], headers[0][1], response

    def json_call(self, path="/api/bootstrap", payload=None, **kw):
        status, headers, body=self.call(path,payload,**kw)
        return status,json.loads(body)

    def test_bootstrap_redacted(self):
        status, data=self.json_call()
        self.assertEqual(status,"200 OK")
        self.assertEqual(data["projects"][0]["script"],"")
        self.assertEqual(len(data["qa"]["results"]),5)
        self.assertEqual(data["models"]["generation_authorized_count"],0)
        self.assertFalse(data["policy"]["generation_authorized"])
        self.assertFalse(data["policy"]["release_authorized"])
        self.assertEqual(data["voice_registry"]["voices"],[])
        self.assertNotIn("model_bin_sha256",data["qa"])
        self.assertEqual(len(data["repair"]["clips"]),5)
        self.assertEqual(data["repair"]["preview"]["clip_id"],"D01")
        self.assertNotIn("sha256",json.dumps(data["repair"]))
        self.assertFalse(data["repair"]["release_authorized"])

    def test_auth_host_origin(self):
        for overrides in ({"HTTP_AUTHORIZATION":"Bearer bad"}, {"HTTP_HOST":"evil.test"},
                          {"HTTP_ORIGIN":"https://evil.test"}):
            self.assertEqual(self.call(**overrides)[0],"403 Forbidden")
        with self.assertRaises(PolicyError):
            StudioApplication(self.store,"short",3923)

    def test_static_csp(self):
        for path in ("/","/studio.css","/studio.js"):
            status,headers,body=self.call(path,HTTP_AUTHORIZATION="")
            self.assertEqual(status,"200 OK")
            self.assertIn("connect-src 'self'",headers["Content-Security-Policy"])
            self.assertEqual(headers["Cache-Control"],"no-store")
            self.assertTrue(body)
        self.assertEqual(self.call("/../studio_store.py")[0],"404 Not Found")

    def test_create_update_persistence_and_stale_revision(self):
        st,p=self.json_call("/api/projects/create",{"title":"اختبار","integration":"podcast"})
        self.assertEqual(st,"200 OK")
        self.assertEqual(p["source"],"user_draft")
        payload={k:p[k] for k in ("id","title","script","integration","state","revision")}
        payload.update(script="وش رايك؟",state="review")
        st,p2=self.json_call("/api/projects/update",payload)
        self.assertEqual(st,"200 OK")
        self.assertEqual(p2["revision"],2)
        self.assertEqual(self.json_call("/api/projects/update",payload)[0],"400 Bad Request")
        self.assertIn(p2,StudioStore(self.root).list_projects())

    def test_reject_unknown_and_release(self):
        for p in ({"title":"x","integration":"cloud"},{"title":"x","integration":"none","provider":"paid"},
                  {"title":" ","integration":"none"},{"title":"x"*121,"integration":"none"}):
            self.assertEqual(self.json_call("/api/projects/create",p)[0],"400 Bad Request")
        p=self.store.list_projects()[0]
        payload={k:p[k] for k in ("id","title","script","integration","state","revision")}
        for changes in ({"state":"released"},{"script":"x"*20001},{"revision":True},{"source":"v5_redacted"}):
            self.assertEqual(self.json_call("/api/projects/update",dict(payload,**changes))[0],"400 Bad Request")
        for route in ("/api/generate","/api/publish","/api/voice/clone","/api/model/download"):
            self.assertEqual(self.call(route,{})[0],"404 Not Found")

    def test_preview_never_replaces(self):
        st, data=self.json_call("/api/lexicon/preview",{"text":"دراس"})
        self.assertEqual(st,"200 OK")
        self.assertFalse(data["replacement_applied"])
        self.assertFalse(data["generation_authorized"])
        self.assertEqual(self.json_call("/api/lexicon/preview",{"text":"a","provider":"external"})[0],"400 Bad Request")

    def test_private_brand_png_auth_and_bounds(self):
        import base64
        logo=self.root/"logo.png"
        logo.write_bytes(base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a7s0AAAAASUVORK5CYII="))
        self.app=StudioApplication(self.store,"x"*32,3923,load_brand_logo(logo))
        self.assertTrue(self.json_call()[1]["brand"]["private_png_available"])
        self.assertEqual(self.call("/api/brand-logo",HTTP_AUTHORIZATION="")[0],"403 Forbidden")
        status,headers,data=self.call("/api/brand-logo")
        self.assertEqual(status,"200 OK");self.assertEqual(headers["Content-Type"],"image/png")
        self.assertEqual(data,logo.read_bytes())
        logo.write_bytes(b"<svg/>")
        with self.assertRaises(PolicyError):load_brand_logo(logo)
    def test_desktop_proof_is_challenge_bound(self):
        import hmac
        challenge="a"*64
        status,p=self.json_call("/api/desktop-proof",HTTP_AUTHORIZATION="",HTTP_X_JOUSHEN_CHALLENGE=challenge)
        self.assertEqual(status,"200 OK")
        self.assertEqual(p["proof"],hmac.digest(b"x"*32,("joushen-desktop-v1:3923:"+challenge).encode(),"sha256").hex())
        self.assertNotIn("token",p)
        self.assertEqual(self.json_call("/api/desktop-proof",HTTP_AUTHORIZATION="")[0],"403 Forbidden")
        self.assertEqual(self.json_call("/api/desktop-proof",HTTP_X_JOUSHEN_CHALLENGE=challenge,HTTP_ORIGIN="https://bad.invalid")[0],"403 Forbidden")
    def test_handoff_saved_revision_only(self):
        project=self.store.list_projects()[0]
        status,p=self.json_call("/api/handoff",{"id":project["id"],"revision":project["revision"]})
        self.assertEqual(status,"200 OK")
        self.assertEqual(p["schema"],"joushen.voice.handoff.v2")
        self.assertFalse(p["release_authorized"])
        self.assertNotIn("script",p)
        self.assertEqual(self.json_call("/api/handoff",{"id":project["id"],"revision":999})[0],"400 Bad Request")
        self.assertEqual(self.json_call("/api/handoff",{"id":project["id"],"revision":True})[0],"400 Bad Request")

    def test_input_limits(self):
        self.assertEqual(self.call("/api/projects/create",{},CONTENT_LENGTH="120001")[0],"400 Bad Request")
        self.assertEqual(self.call("/api/projects/create",{},CONTENT_TYPE="text/plain")[0],"415 Unsupported Media Type")

    @unittest.skipUnless(os.name=="posix","POSIX permissions")
    def test_private_permissions(self):
        self.assertEqual(self.store.path.stat().st_mode&0o777,0o600)
        self.root.chmod(0o755)
        try:
            with self.assertRaises(PolicyError): StudioStore(self.root)
        finally: self.root.chmod(0o700)

    def test_symlink_and_repo_block(self):
        with tempfile.TemporaryDirectory() as d:
            target=Path(d)/"target";target.write_text("private")
            (self.root/"studio.sqlite3").unlink()
            (self.root/"studio.sqlite3").symlink_to(target)
            with self.assertRaises(PolicyError): StudioStore(self.root)
        with self.assertRaises(PolicyError): StudioStore(Path(__file__).parent)

if __name__=="__main__": unittest.main()
