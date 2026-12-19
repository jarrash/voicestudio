"""M3.5 experimental bounded-window ASR. Observations, not reference or release."""
from __future__ import annotations

from .acceptance import exact, num, require
from .repair import timed_words, tokens
from .zero_cost import PolicyError

RATE=16000
CORE=4*RATE
HALO=RATE//2
ENCODER_FRAMES=500  # 5s at Whisper's 10ms mel hop; not just shorter audio padded to 30s.
SUPPORTED={"faster-whisper":"1.2.1","ctranslate2":"4.9.4","numpy":"2.3.5"}


def window_plan(samples):
    require(type(samples) is int and 0<samples<=int(60.1*RATE),"Invalid decoded sample count")
    return [{"index":i,"core_start":a,"core_end":min(a+CORE,samples),
             "input_start":max(0,a-HALO),"input_end":min(samples,a+CORE+HALO)}
            for i,a in enumerate(range(0,samples,CORE),1)]


def short_encoder_class(base,stage=lambda _s:None):
    """Version-pinned adapter: upstream pads mel frames to 3000 before encode.
    Crop the actual encoder input, otherwise slicing audio alone does not reduce that dimension.
    """
    class ShortEncoder(base):
        def encode(self,features):
            require(features.ndim in (2,3) and features.shape[-1]==3000,"Unsupported upstream encoder input")
            stage("short_encode")
            result=super().encode(features[..., :ENCODER_FRAMES].copy())
            self._joushen_short_encode_calls=getattr(self,"_joushen_short_encode_calls",0)+1
            stage("inference")
            return result

        def generate_with_fallback(self,encoder_output,prompt,tokenizer,options):
            require(options.max_new_tokens==96,"Unsupported generation limit")
            result=super().generate_with_fallback(encoder_output,prompt,tokenizer,options)
            sequences=result[0].sequences_ids
            # Check raw selected sequence before upstream segmentation can discard trailing tokens.
            if len(sequences)!=1 or len(sequences[0])>=96:
                stage("validation_token_cap");raise PolicyError("Raw generation token cap reached")
            return result
    return ShortEncoder


def window_words(sections,duration,stage=lambda _s:None):
    """Validate every observed token; silence is a valid empty observation, not a quality verdict."""
    num(duration,0.001,5)
    rows=[]
    for section in sections:
        for w in section.words or []:
            try:require(isinstance(w.word,str) and len(w.word)<=200)
            except PolicyError:stage("validation_token_shape");raise
            try:a=num(float(w.start),0,duration);b=num(float(w.end),a,duration);c=num(float(w.probability),0,1)
            except (PolicyError,ValueError,TypeError,OverflowError):stage("validation_window_bounds");raise
            if not any(ch.isalnum() for ch in w.word):continue
            try:require(len(tokens(w.word))==1,"One observed token per row")
            except PolicyError:stage("validation_token_shape");raise
            rows.append({"word":w.word.strip(),"start_s":a,"end_s":b,"confidence":c})
            if len(rows)>256:stage("validation_token_cap");raise PolicyError("Too many window observations")
    if rows:
        try:timed_words(rows,duration)
        except PolicyError:stage("validation_window_overlap");raise
    return rows


def stitch(samples,windows):
    """Keep original ASR timestamps plus exact input offset.
    Midpoint ownership limits duplicate context results. Conflicting overlapping
    owned observations fail closed; no clipping, invented timings or auto-repair.
    """
    plan=window_plan(samples)
    require(isinstance(windows,list) and len(windows)==len(plan),"All windows must be processed")
    owned=[];excluded=0
    for expected,record in zip(plan,windows):
        exact(record,{"window","words"})
        require(record["window"]==expected and all(type(v) is int for v in record["window"].values()),"Window plan mismatch")
        rows=record["words"]
        require(isinstance(rows,list) and len(rows)<=256)
        duration=(expected["input_end"]-expected["input_start"])/RATE
        if rows:timed_words(rows,duration)
        require(all(0<len(w["word"])<=200 for w in rows),"Invalid window word bound")
        for w in rows:
            offset=expected["input_start"]/RATE
            a=w["start_s"]+offset;b=w["end_s"]+offset
            midpoint=(a+b)/2
            if (expected["core_start"]/RATE<=midpoint<expected["core_end"]/RATE
                    or expected["core_end"]==samples and midpoint==samples/RATE):
                owned.append({"word":w["word"],"start_s":a,"end_s":b,"confidence":w["confidence"]})
                require(len(owned)<=256,"Clip word bound exceeded")
            else:excluded+=1
    # Strict final order and overlap check, never silently discard an ownership conflict.
    timed_words(owned,samples/RATE)
    return owned,excluded


def transcribe_windows(audio,engine,stage=lambda _s:None,progress=lambda _n,_total:None):
    plan=window_plan(len(audio));records=[]
    for window in plan:
        stage("inference")
        sections,_=engine.transcribe(audio[window["input_start"]:window["input_end"]],language="ar",
            task="transcribe",beam_size=1,best_of=1,temperature=0.0,vad_filter=False,
            word_timestamps=True,condition_on_previous_text=False,chunk_length=5,max_new_tokens=96)
        sections=list(sections)
        # Conservative guard against a capped sequence; do not claim complete observations.
        if sum(len(s.tokens) for s in sections)>=96:
            stage("validation_token_cap");raise PolicyError("Window token cap reached")
        stage("validate")
        rows=window_words(sections,(window["input_end"]-window["input_start"])/RATE,stage)
        records.append({"window":window,"words":rows})
        progress(len(records),len(plan))
    try:return stitch(len(audio),records)
    except PolicyError:stage("validation_stitch");raise
