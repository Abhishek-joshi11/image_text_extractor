import streamlit as st
from PIL import Image, ImageDraw, ImageFont, ImageOps
import pytesseract
from deep_translator import GoogleTranslator
from langdetect import detect, DetectorFactory
import io
import tempfile
import zipfile
import os
import textwrap

DetectorFactory.seed = 0

st.set_page_config(page_title="Image Translator — Pro", layout="centered")

# ---------- Configuration ----------
# Supported target languages (friendly name -> code used by deep-translator)
LANGUAGES = {
    "Auto-detect (keep original)": "auto",
    "English": "en",
    "Hindi": "hi",
    "Spanish": "es",
    "French": "fr",
    "German": "de",
    "Arabic": "ar",
    "Chinese (Simplified)": "zh-CN",
    "Japanese": "ja",
    "Portuguese": "pt",
    "Russian": "ru",
    "Italian": "it"
}

SUPPORTED_IMAGE_TYPES = ["png", "jpg", "jpeg", "tif", "tiff", "bmp"]

# ---------- Helper functions ----------
def ocr_image(pil_image: Image.Image) -> str:
    """Simple OCR with basic preprocessing using pytesseract."""
    try:
        img = pil_image.convert("RGB")
        img = ImageOps.exif_transpose(img)
        gray = ImageOps.grayscale(img)
        # Resize down if huge
        max_dim = 2000
        if max(gray.size) > max_dim:
            ratio = max_dim / max(gray.size)
            new_size = (int(gray.width * ratio), int(gray.height * ratio))
            gray = gray.resize(new_size, Image.LANCZOS)
        text = pytesseract.image_to_string(gray)
        return text.strip()
    except Exception as e:
        st.error(f"OCR error: {e}")
        return ""

def translate_text(text: str, target_lang_code: str) -> str:
    """Translate using Deep Translator (Google). source='auto' lets it auto-detect."""
    if not text:
        return ""
    try:
        # deep-translator accepts 'auto' as source language via GoogleTranslator
        translated = GoogleTranslator(source='auto', target=target_lang_code).translate(text)
        return translated
    except Exception as e:
        st.error(f"Translation error: {e}")
        return ""

def render_translated_image(original: Image.Image, translated_text: str, font_path: str = None) -> Image.Image:
    """Render translated text below the original image. Optional font_path for non-Latin scripts."""
    try:
        if font_path and os.path.exists(font_path):
            font = ImageFont.truetype(font_path, size=20)
        else:
            font = ImageFont.load_default()
    except Exception:
        font = ImageFont.load_default()

    img = original.convert("RGB")
    draw_dummy = ImageDraw.Draw(img)
    try:
        _, line_h = draw_dummy.textsize("A", font=font)
    except Exception:
        line_h = 16

    wrapped_lines = []
    for p in translated_text.splitlines():
        if p.strip():
            wrapped_lines.extend(textwrap.wrap(p, width=70))
        else:
            wrapped_lines.append("")

    text_height = (len(wrapped_lines) + 1) * (line_h + 6) + 20
    new_w = max(img.width, 800)
    new_h = img.height + text_height
    new_img = Image.new("RGB", (new_w, new_h), color=(255, 255, 255))
    x_offset = (new_w - img.width) // 2
    new_img.paste(img, (x_offset, 0))
    draw = ImageDraw.Draw(new_img)
    draw.line([(10, img.height + 5), (new_w - 10, img.height + 5)], fill=(200, 200, 200), width=1)
    x_text = 20
    y_text = img.height + 15
    for line in wrapped_lines:
        draw.text((x_text, y_text), line, fill=(0, 0, 0), font=font)
        y_text += line_h + 6
    return new_img

def sanitize_filename(name: str) -> str:
    """Return filesystem-safe filename."""
    keepchars = (" ", ".", "_", "-")
    return "".join(c for c in name if c.isalnum() or c in keepchars).rstrip()

# ---------- UI ----------
st.title("🖼️ Image Translator — Batch + ZIP + Render")
st.markdown("""
Upload one or more images (drag & drop supported).  
App will extract text with **Tesseract OCR**, translate using **Google (via deep-translator)**,  
and let you download translations individually or as a ZIP. Optionally render translations back onto images.
""")

with st.expander("Setup / Notes", expanded=False):
    st.markdown("""
    * Make sure system **Tesseract** is installed and visible (or enter path below).  
    * For good OCR results, provide clear, high-resolution images.  
    * For non-Latin scripts (Hindi/Arabic), upload a matching TTF font when rendering back onto images.  
    """)
    st.markdown("Tesseract path if not in PATH (Windows):")
    tpath = st.text_input("Full path to tesseract.exe (leave blank if already in PATH)", value=r"C:\Program Files\Tesseract-OCR\tesseract.exe")
    if tpath and os.path.exists(tpath):
        pytesseract.pytesseract.tesseract_cmd = tpath

# Uploads and options
uploaded_files = st.file_uploader(
    "Upload images (multiple)", type=SUPPORTED_IMAGE_TYPES, accept_multiple_files=True
)
target_lang_name = st.selectbox("Translate to:", list(LANGUAGES.keys()), index=1)
target_lang_code = LANGUAGES[target_lang_name]

render_images = st.checkbox("Render translated text back onto images (PNG)", value=False)
font_upload = None
if render_images:
    font_upload = st.file_uploader("Optional: upload TTF font for rendering (supports Hindi/Arabic)", type=["ttf", "otf"])

auto_detect_source = st.checkbox("Auto-detect source language for translation (recommended)", value=True)

# Process button
if st.button("Start batch translation"):
    if not uploaded_files:
        st.warning("Please upload at least one image.")
        st.stop()

    # prepare outputs in temp folder and zip
    tmp_dir = tempfile.mkdtemp(prefix="img_trans_")
    zip_buffer = io.BytesIO()
    results = []
    progress_bar = st.progress(0)
    total = len(uploaded_files)
    for idx, uploaded in enumerate(uploaded_files, start=1):
        try:
            # Read image
            image = Image.open(uploaded).convert("RGB")
        except Exception as e:
            st.error(f"Could not open {uploaded.name}: {e}")
            continue

        # OCR
        with st.spinner(f"OCR: {uploaded.name}"):
            extracted = ocr_image(image)
        st.write(f"**{uploaded.name} — Extracted text (first 200 chars):**")
        st.text(extracted[:200] + ("..." if len(extracted) > 200 else ""))

        # If auto-detect desired, we can detect language (for debugging/visibility)
        if auto_detect_source and extracted.strip():
            try:
                detected = detect(extracted)
            except Exception:
                detected = "unknown"
        else:
            detected = "auto"

        # Translate
        if not extracted.strip():
            translated = ""
            st.warning(f"No text found in {uploaded.name}")
        else:
            with st.spinner(f"Translating: {uploaded.name}"):
                # deep-translator uses source='auto' internally
                translated = translate_text(extracted, target_lang_code)

        # Save text file
        base_name = os.path.splitext(uploaded.name)[0]
        safe_base = sanitize_filename(base_name) or f"image_{idx}"
        text_filename = f"{safe_base}_translated_{target_lang_code}.txt"
        text_path = os.path.join(tmp_dir, text_filename)
        with open(text_path, "w", encoding="utf-8") as f:
            header = f"Source detect: {detected}\nOriginal file: {uploaded.name}\n\n"
            f.write(header)
            f.write(translated if translated else "[No translation produced]\n")

        # Optionally render translated image
        img_out_path = None
        if render_images and translated:
            font_path = None
            if font_upload:
                # save uploaded font to temp and pass its path
                tmp_font_path = os.path.join(tmp_dir, f"uploaded_font{os.path.splitext(font_upload.name)[1]}")
                with open(tmp_font_path, "wb") as ff:
                    ff.write(font_upload.read())
                font_path = tmp_font_path
            rendered_img = render_translated_image(image, translated, font_path=font_path)
            img_out_filename = f"{safe_base}_translated.png"
            img_out_path = os.path.join(tmp_dir, img_out_filename)
            rendered_img.save(img_out_path, format="PNG")

        results.append({
            "original_name": uploaded.name,
            "text_path": text_path,
            "img_path": img_out_path
        })

        # update progress
        progress_bar.progress(idx / total)

    # create ZIP of everything
    with zipfile.ZipFile(zip_buffer, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for r in results:
            zf.write(r["text_path"], arcname=os.path.basename(r["text_path"]))
            if r["img_path"]:
                zf.write(r["img_path"], arcname=os.path.basename(r["img_path"]))
    zip_buffer.seek(0)

    st.success("Batch translation complete ✅")
    st.download_button(
        "📦 Download all translations (ZIP)",
        data=zip_buffer,
        file_name=f"translations_{target_lang_code}.zip",
        mime="application/zip"
    )

    # Show individual downloads and previews
    st.markdown("### Individual results")
    for r in results:
        st.markdown(f"**{os.path.basename(r['text_path'])}**")
        try:
            with open(r["text_path"], "r", encoding="utf-8") as tf:
                txt_preview = tf.read()
                st.text_area("Translated text preview", value=txt_preview, height=160)
        except Exception as e:
            st.warning(f"Cannot preview text file: {e}")

        st.download_button(
            label=f"Download {os.path.basename(r['text_path'])}",
            data=open(r["text_path"], "rb"),
            file_name=os.path.basename(r["text_path"]),
            mime="text/plain"
        )

        if r["img_path"]:
            try:
                st.image(r["img_path"], caption=f"Rendered: {os.path.basename(r['img_path'])}", use_column_width=True)
                with open(r["img_path"], "rb") as fimg:
                    st.download_button(
                        label=f"Download {os.path.basename(r['img_path'])}",
                        data=fimg,
                        file_name=os.path.basename(r["img_path"]),
                        mime="image/png"
                    )
            except Exception as e:
                st.warning(f"Cannot show/download image: {e}")
