import pathlib
from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

router = APIRouter(tags=["UI"])

# Resolve template path relative to this file: src/templates
_current_file = pathlib.Path(__file__).resolve()
TEMPLATES_PATH = _current_file.parent.parent.parent / "templates"
print(f"Templates Directory: {TEMPLATES_PATH.absolute()} exists={TEMPLATES_PATH.exists()}")

templates = Jinja2Templates(directory=str(TEMPLATES_PATH))

@router.get("/", response_class=HTMLResponse)
async def get_index(request: Request):
    """Main Smart Shelf Dashboard."""
    return templates.TemplateResponse("shelf_ui.html", {"request": request})
