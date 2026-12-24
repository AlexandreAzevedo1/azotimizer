import sys
from pathlib import Path
import webview
from backend import AzotimizerAPI


def get_base_dir() -> Path:
    """Return bundle root when frozen with PyInstaller, or source dir in dev."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)
    return Path(__file__).resolve().parent


def main() -> None:
    api = AzotimizerAPI()
    base_dir = get_base_dir()
    ui_path = (base_dir / "ui" / "index.html").as_uri()
    window = webview.create_window(
        title="AZOTIMIZER",
        url=ui_path,
        js_api=api,
        width=1240,
        height=780,
        min_size=(1060, 680),
        frameless=True,
        easy_drag=False,
        background_color="#09090b",
    )
    api.attach_window(window)
    webview.start(debug=False)


if __name__ == "__main__":
    main()
