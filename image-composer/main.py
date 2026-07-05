from pathlib import Path

import streamlit as st

from composer import compose, get_all_products

PROJECT_ROOT = Path(__file__).resolve().parent
BG_DIR = PROJECT_ROOT / "bg"
RESULT_DIR = PROJECT_ROOT / "result"
SOURCE_DIR = Path.home() / "Desktop" / "Brand_Product_Images"


def main():
    st.title("상품 이미지 합성기")

    BG_DIR.mkdir(exist_ok=True)
    RESULT_DIR.mkdir(exist_ok=True)

    # ── 배경 이미지 스캔 ────────────────────────────────────────────────────
    bg_files = sorted(
        p for p in BG_DIR.iterdir()
        if p.is_file() and p.suffix.lower() in {".png", ".jpg", ".jpeg"}
    )
    if not bg_files:
        st.warning(f"bg/ 폴더에 배경 이미지를 넣어주세요.\n경로: `{BG_DIR}`\n\n예: `bag.png`, `shoes.png`")
        st.stop()

    # ── 소스 폴더 확인 ──────────────────────────────────────────────────────
    if not SOURCE_DIR.exists():
        st.error(f"소스 폴더를 찾을 수 없습니다: `{SOURCE_DIR}`\nproduct-info-crawler를 먼저 실행해 이미지를 수집해주세요.")
        st.stop()

    brand_dirs = sorted(d for d in SOURCE_DIR.iterdir() if d.is_dir())
    if not brand_dirs:
        st.warning("Brand_Product_Images 폴더에 브랜드 데이터가 없습니다.")
        st.stop()

    # ── 배경 선택 ───────────────────────────────────────────────────────────
    st.subheader("배경 이미지")
    col_list, col_preview = st.columns([1, 2])
    with col_list:
        selected_bg_name = st.radio(
            "파일",
            [f.name for f in bg_files],
            format_func=lambda x: x.rsplit(".", 1)[0],
        )
    selected_bg = BG_DIR / selected_bg_name
    with col_preview:
        st.image(str(selected_bg), use_container_width=True)

    st.divider()

    # ── 브랜드 선택 ─────────────────────────────────────────────────────────
    st.subheader("브랜드")
    selected_brand = st.radio(
        "브랜드 선택",
        [d.name for d in brand_dirs],
        horizontal=True,
        label_visibility="collapsed",
    )
    brand_dir = SOURCE_DIR / selected_brand
    products = get_all_products(brand_dir)

    if not products:
        st.warning(f"{selected_brand}에 처리할 PNG 파일이 없습니다. 먼저 product-info-crawler로 이미지를 수집해주세요.")
        st.stop()

    total_images = sum(len(v) for v in products.values())
    st.caption(f"상품 {len(products)}개 · 이미지 {total_images}장")

    st.divider()

    # ── 합성 설정 ────────────────────────────────────────────────────────────
    st.subheader("합성 설정")
    col1, col2 = st.columns(2)
    with col1:
        product_scale = st.slider("상품 크기 (배경 대비 %)", 40, 90, 70) / 100
        shadow_opacity = st.slider("그림자 강도", 0, 100, 65)
    with col2:
        shadow_blur = st.slider("그림자 흐림", 5, 40, 20)

    api_key = ""
    ai_strength = 0.20
    with st.expander("AI 보정 (선택 — Stability AI)"):
        use_ai = st.checkbox("AI 보정 사용", value=False)
        if use_ai:
            api_key = st.text_input("API Key", type="password",
                                     help="platform.stability.ai에서 발급")
            ai_strength = st.slider(
                "보정 강도", 0.10, 0.30, 0.20, step=0.05,
                help="낮을수록 원본 유지. 0.15~0.25 권장",
            )

    st.divider()

    if st.button("합성 시작", type="primary"):
        progress = st.progress(0.0, text="시작 중...")
        status = st.empty()
        errors: list[str] = []
        done = 0

        for ref, png_paths in products.items():
            for png_path in png_paths:
                status.caption(f"{ref} / {png_path.name} 처리 중...")
                output_path = RESULT_DIR / selected_brand / ref / (png_path.stem + ".jpg")

                try:
                    compose(
                        product_path=png_path,
                        bg_path=selected_bg,
                        output_path=output_path,
                        product_scale=product_scale,
                        shadow_opacity=shadow_opacity,
                        shadow_blur=shadow_blur,
                        api_key=api_key if use_ai else "",
                        ai_strength=ai_strength,
                    )
                except Exception as exc:
                    errors.append(f"{ref}/{png_path.name}: {exc}")

                done += 1
                progress.progress(done / total_images, text=f"{done}/{total_images}")

        status.empty()
        progress.progress(1.0, text="완료!")

        if errors:
            st.warning(f"{len(errors)}건 실패:")
            for err in errors:
                st.caption(f"• {err}")
        else:
            st.success(f"완료! 저장 위치: `{RESULT_DIR / selected_brand}`")


if __name__ == "__main__":
    main()
