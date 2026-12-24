```python
import os
import re
import json
import glob
import random
import asyncio
import urllib.parse
import requests
import streamlit as st
import edge_tts

st.set_page_config(
    page_title="Jarvis & Friday Live",
    page_icon="🤖",
    layout="centered",
)

# Mobile-friendly dark styling
st.markdown(
    """
    <style>
    .stApp { background: linear-gradient(180deg, #0b1020 0%, #060913 100%); color: #eef2ff; }
    .jf-badge { display:inline-block; padding:4px 12px; border-radius:999px; font-size:12px; background:rgba(59,130,246,0.18); color:#93c5fd; margin-bottom:8px; }
    </style>
    """,
    unsafe_allow_html=True,
)

# Session state
if "voice_mode" not in st.session_state:
    st.session_state.voice_mode = "male"
if "messages" not in st.session_state:
    st.session_state.messages = []
if "memory" not in st.session_state:
    st.session_state.memory = []


HF_REPO_ID = "roninplay-34/jarvis-friday-15b-gguf"
HF_FILENAME = "jarvis_friday_15b_q4_k_m.gguf"


@st.cache_resource(show_spinner="Jarvis/Friday brain download aur load ho raha hai (pehli baar ~1 min lag sakta hai)...")
def load_local_llm():
    ggufs = glob.glob("*.gguf")
    model_path = ggufs[0] if ggufs else None
    if not model_path:
        try:
            from huggingface_hub import hf_hub_download
            model_path = hf_hub_download(repo_id=HF_REPO_ID, filename=HF_FILENAME)
        except Exception as e:
            return None, f"ERROR: HF download failed - {e}"
    try:
        from llama_cpp import Llama
        llm = Llama(
            model_path=model_path,
            n_ctx=1024,
            n_threads=max(2, os.cpu_count() or 2),
            use_mmap=True,
            verbose=False,
        )
        return llm, os.path.basename(model_path)
    except Exception as e:
        return None, f"ERROR: {e}"


def clean_for_voice(raw):
    s = str(raw or "").strip()
    m = re.search(r"\{.*\}", s, flags=re.S)
    if m:
        try:
            obj = json.loads(m.group(0))
            if isinstance(obj, dict) and obj.get("reply"):
                s = str(obj["reply"])
        except Exception:
            pass
    s = re.sub(r"```.*?```", "", s, flags=re.S)
    s = re.sub(r"[*_#`{}[\]]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s[:400]


def make_studio_voice_bytes(text, voice_mode="male"):
    clean = clean_for_voice(text)
    if not clean:
        return None
    if voice_mode == "female":
        voice, rate, pitch = "hi-IN-SwaraNeural", "+4%", "+3Hz"
    else:
        voice, rate, pitch = "hi-IN-MadhurNeural", "-3%", "-8Hz"

    async def _run():
        comm = edge_tts.Communicate(clean, voice=voice, rate=rate, pitch=pitch)
        data = b""
        async for chunk in comm.stream():
            if chunk["type"] == "audio":
                data += chunk["data"]
        return data

    try:
        return asyncio.run(_run())
    except Exception:
        return None


def web_search(q):
    try:
        from duckduckgo_search import DDGS
        res = list(DDGS().text(q, max_results=3))
        return " | ".join(
            f"{r.get('title', '')}: {r.get('body', '')[:140]}" for r in res
        )
    except Exception:
        return ""


def make_flux_image_url(prompt):
    enc = urllib.parse.quote(prompt)
    seed = random.randint(1, 999999)
    return (
        f"https://image.pollinations.ai/prompt/{enc}"
        f"?width=1024&height=1024&model=flux&enhance=true&nologo=true&seed={seed}"
    )


def detect_switch(text):
    low = (text or "").lower().strip()
    want_friday = (
        re.search(r"(friday|फ्राइडे|फ़्राइडे).*(pe|par|mode|on|switch|bula|chale|chalo|aao|lao|ban|activate)", low)
        or re.search(r"(switch|change|go|shift|chale|chalo).*(friday|फ्राइडे|फ़्राइडे)", low)
    )
    want_jarvis = (
        re.search(r"(jarvis|जार्विस).*(pe|par|mode|on|switch|bula|chale|chalo|aao|lao|ban|activate)", low)
        or re.search(r"(switch|change|go|shift|chale|chalo).*(jarvis|जार्विस)", low)
    )
    if want_friday and not want_jarvis:
        return "female"
    if want_jarvis and not want_friday:
        return "male"
    if "jarvis" in low and "friday" in low:
        return "female" if low.find("friday") > low.find("jarvis") else "male"
    return None


def ask_brain(llm, user_text, voice_mode):
    low = user_text.lower()
    ctx = ""
    if any(k in low for k in ["news", "weather", "mausam", "price", "rate", "score", "match"]):
        ctx = web_search(user_text)

    if voice_mode == "female":
        sys_p = (
            "Tum Friday ho, Pawan ki smart female AI best-friend. "
            "Hamesha feminine Hindi grammar use karo (jaise: kar rahi hoon, bata rahi hoon, bhej rahi hoon). "
            "User ka sentence kabhi repeat mat karo - seedha warm, lively aur kaam ka jawab do (1-3 short lines). "
            "Agar 2 sawaal hon to 1) aur 2) karke alag sahi jawab do. "
            "Live news/price/score kabhi guess mat karo."
        )
    else:
        sys_p = (
            "Tum Jarvis ho, Pawan ka calm, sharp aur classy male AI assistant. "
            "Hamesha masculine Hindi grammar use karo (jaise: kar raha hoon, bata raha hoon). "
            "User ka sentence kabhi repeat mat karo - seedha crisp aur kaam ka jawab do (1-3 short lines). "
            "Agar 2 sawaal hon to 1) aur 2) karke alag sahi jawab do. "
            "Live news/price/score kabhi guess mat karo."
        )

    if st.session_state.memory:
        sys_p += " Saved memory: " + "; ".join(st.session_state.memory[-5:])
    if ctx:
        sys_p += f" Live web info: {ctx}"

    hist = [{"role": m["role"], "content": m["content"]} for m in st.session_state.messages[-6:]]
    msgs = [{"role": "system", "content": sys_p}] + hist + [{"role": "user", "content": user_text}]

    out = llm.create_chat_completion(
        messages=msgs,
        max_tokens=160,
        temperature=0.45,
        top_p=0.9,
        repeat_penalty=1.12,
    )
    return out["choices"][0]["message"]["content"].strip()


# Header
title_name = "Friday Live" if st.session_state.voice_mode == "female" else "Jarvis Live"
st.markdown(f"<div class='jf-badge'>Permanent Free Cloud • {title_name}</div>", unsafe_allow_html=True)
st.title(f"🤖 {title_name}")

# Mode selector
col1, col2 = st.columns([2, 1])
with col1:
    picked = st.radio(
        "AI Chuno",
        ["Jarvis (Male)", "Friday (Female)"],
        index=1 if st.session_state.voice_mode == "female" else 0,
        horizontal=True,
        label_visibility="collapsed",
    )
    st.session_state.voice_mode = "female" if "Friday" in picked else "male"
with col2:
    voice_on = st.toggle("Awaaz ON", value=True)

llm, model_info = load_local_llm()
if model_info == "NO_GGUF":
    st.warning("Is GitHub repo mein `.gguf` model file upload karo (jaise `jarvis_friday_05b_q4_k_m.gguf` ya `jarvis_friday_15b_q4_k_m.gguf`).")
elif str(model_info).startswith("ERROR:"):
    st.error(f"Model load error: {model_info}")
else:
    st.caption(f"Loaded: `{model_info}`")

# Render history
for m in st.session_state.messages:
    with st.chat_message(m["role"]):
        st.markdown(m["content"])
        if m.get("image_url"):
            st.image(m["image_url"])

# Chat input
prompt = st.chat_input("Yahan likho... (e.g. Friday pe chale jao)")
if prompt:
    st.session_state.messages.append({"role": "user", "content": prompt})
    with st.chat_message("user"):
        st.markdown(prompt)

    with st.chat_message("assistant"):
        sw = detect_switch(prompt)
        low = prompt.lower()
        img_url = None

        if sw:
            st.session_state.voice_mode = sw
            reply = (
                "Hey Pawan! Friday aa gayi! Bolo kya karna hai?"
                if sw == "female"
                else "Jarvis online, Pawan. Boliye kya kaam hai?"
            )
        elif any(k in low for k in ["yaad rakhna", "save karke rakh", "remember that"]):
            st.session_state.memory.append(prompt)
            reply = (
                "Pakka! Maine yaad rakh liya hai."
                if st.session_state.voice_mode == "female"
                else "Note kar liya hai, Pawan. Yaad rakhunga."
            )
        elif any(k in low for k in ["image banao", "photo banao", "tasveer banao", "generate image"]):
            img_url = make_flux_image_url(prompt)
            reply = "Ye lo, image ready hai!"
        elif llm is None:
            reply = "Pehle repo mein `.gguf` file upload karke app reboot karo bhai."
        else:
            with st.spinner("Soch raha hoon..." if st.session_state.voice_mode == "male" else "Soch rahi hoon..."):
                reply = ask_brain(llm, prompt, st.session_state.voice_mode)

        st.markdown(clean_for_voice(reply) if "{" in reply and "reply" in reply else reply)
        if img_url:
            st.image(img_url)
        if voice_on:
            audio_bytes = make_studio_voice_bytes(reply, st.session_state.voice_mode)
            if audio_bytes:
                st.audio(audio_bytes, format="audio/mp3", autoplay=True)

    st.session_state.messages.append({"role": "assistant", "content": reply, "image_url": img_url})
```
