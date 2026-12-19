"""Optional local browser smoke test. Requires Playwright and local Chromium; no downloads.
Run against a disposable owner-private state directory; test creates synthetic projects.
"""
import io
import hashlib
import json
import math
import os
import struct
import wave
from playwright.sync_api import sync_playwright

def main():
    buf=io.BytesIO()
    with wave.open(buf,"wb") as wav:
        wav.setnchannels(1);wav.setsampwidth(2);wav.setframerate(8000)
        wav.writeframes(b"".join(struct.pack("<h",int(8000*math.sin(i*0.1))) for i in range(8000)))
    audio=buf.getvalue()
    digest=hashlib.sha256(audio).hexdigest()
    qa={"schema":"joushen.voice.private-qa.v1","campaign_version":"v5","mode":"zero_cost_local","threshold":0.5,"reference_script":"not_supplied","human_review":"pending","auto_repair_applied":False,"model_bin_sha256":"a"*64,
        "clips":[{"clip_id":f"D{i:02d}","source_sha256":digest,"review_all_dialogue":True,"issues":[{"word":"اختبار","start_s":0.2,"end_s":0.3,"confidence":0.2,"status":"needs_native_review","reason":"low_asr_confidence","confirmed_error":False}]} for i in range(1,6)]}
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=os.environ.get("CHROMIUM_PATH","/usr/bin/chromium"),args=["--no-sandbox"])
        page=browser.new_page(viewport={"width":1440,"height":1000},accept_downloads=True)
        errors=[]; requests=[]
        page.on("pageerror",lambda e:errors.append(str(e)))
        page.on("request",lambda r:requests.append(r.url))
        page.goto(os.environ.get("STUDIO_URL","http://127.0.0.1:3923"))
        page.locator("#token").fill(os.environ["JOUSHEN_STUDIO_TOKEN"])
        page.locator("#unlock-form button[type=submit]").click()
        page.locator("#studio").wait_for(state="visible")
        page.locator("#project-list button").filter(has_text="V5").click()
        assert page.locator("#metric-confidence").inner_text()=="81.4%"
        page.locator("#calibration-sample").click()
        page.locator("#script-input").fill("دراس")
        page.locator("#preview").click()
        page.locator("#suggestions .suggestion").first.wait_for()
        # Save draft and switch language, retaining text.
        page.locator("#save").click()
        page.locator("#toast").wait_for()
        prior=page.locator("#script-input").input_value()
        page.locator("#lang").click()
        assert page.locator("html").get_attribute("dir")=="ltr"
        assert page.locator("#script-input").input_value()==prior
        page.locator("#media-file").set_input_files({"name":"test.wav","mimeType":"audio/wav","buffer":audio})
        page.locator("#qa-file").set_input_files({"name":"test.json","mimeType":"application/json","buffer":json.dumps(qa).encode()})
        page.wait_for_function("document.querySelector('#marker-list button') && !document.querySelector('#marker-list button').disabled")
        page.locator("#marker-list button").click()
        assert abs(page.locator("#media-player").evaluate("(e)=>e.currentTime")-.2)<.1
        page.locator("#nav [data-view=quality]").click()
        assert page.locator(".quality-row").count()==5
        page.locator("#nav [data-view=compare]").click()
        for k in ["a","b"]:
            page.locator("#sample-"+k).set_input_files({"name":"test.wav","mimeType":"audio/wav","buffer":audio})
            page.locator("#rating-"+k+"-naturalness").select_option("4")
        with page.expect_download() as batch:
            page.locator("#export-ratings").click()
        payload=json.load(open(batch.value.path()))
        assert payload["ratings"]["a"]["naturalness"]==4 and not payload["release_authorized"]
        page.locator("#nav [data-view=models]").click()
        assert page.locator(".model-row").count()==5
        page.locator("#nav [data-view=integrations]").click()
        with page.expect_download() as batch:
            page.locator("#export-handoff").click()
        assert not json.load(open(batch.value.path()))["generation_authorized"]
        page.locator("#nav [data-view=editor]").click()
        page.locator("#lang").click()
        if os.environ.get("STUDIO_SCREENSHOT"):page.screenshot(path=os.environ["STUDIO_SCREENSHOT"],full_page=True)
        page.set_viewport_size({"width":390,"height":844})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.locator("#add-project").click()
        page.locator("#new-title").fill("Synthetic test")
        page.locator("#new-form button[type=submit]").click()
        page.wait_for_function("document.querySelector('#project-title').textContent==='Synthetic test'")
        assert page.locator("#metric-confidence").inner_text()=="—"
        page.locator("#lock").click()
        page.locator("#unlock").wait_for()
        assert not errors,errors
        assert all(r.startswith(os.environ.get("STUDIO_URL","http://127.0.0.1:3923")+"/") or r.startswith("blob:") for r in requests),requests
        browser.close()
    print("Browser: RTL/LTR, V5, preview, local media hash/seek, A/B export, model gate, handoff, mobile, new project, lock: PASS")

if __name__=="__main__":main()
