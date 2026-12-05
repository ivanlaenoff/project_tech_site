# -*- coding: utf-8 -*-
import hmac
import os
import re
import shutil
import uuid
from datetime import datetime
from typing import Optional

from fastapi import BackgroundTasks, FastAPI, Depends, HTTPException, Form, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import String, cast, or_
from sqlalchemy.orm import Session
from sqladmin import Admin, ModelView
from sqladmin.authentication import AuthenticationBackend
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware import Middleware
from starlette.middleware.sessions import SessionMiddleware

import app.models as models
from app.config import (
    ACCOUNTS_ENABLED, ADMIN_PASSWORD, ADMIN_SECRET, SESSION_SECRET,
    SMTP_FROM, SMTP_HOST, SMTP_PASSWORD, SMTP_PORT, SMTP_TO, SMTP_USER,
    SMTP_USE_SSL,
)
from app.content import PAGES
from app.data import ADMISSION_PLAN, SPECIALTIES
from app.database import Base, SessionLocal, engine
from app.seed import ensure_seed_data

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(BASE_DIR, "static")
TEMPLATES_DIR = os.path.join(BASE_DIR, "templates")
ADMIN_TEMPLATES_DIR = os.path.join(BASE_DIR, "admin_templates")
DOCS_DIR = os.path.join(STATIC_DIR, "docs")

os.makedirs(os.path.join(STATIC_DIR, "news"), exist_ok=True)
os.makedirs(os.path.join(STATIC_DIR, "src"), exist_ok=True)
os.makedirs(DOCS_DIR, exist_ok=True)

app = FastAPI(title="КТТО — Кооперативный техникум Тамбовского облпотребсоюза")

app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
app.mount("/src", StaticFiles(directory=os.path.join(STATIC_DIR, "src")), name="src")


@app.get("/favicon.ico", include_in_schema=False)
async def favicon():
    """Иконка сайта из логотипа — чтобы не было 404 в логах хостинга."""
    from fastapi.responses import FileResponse
    return FileResponse(os.path.join(STATIC_DIR, "src", "logoKTTO.png"),
                        media_type="image/png")

app.add_middleware(SessionMiddleware, secret_key=SESSION_SECRET)


def _template_context(request: Request) -> dict:
    """Общий контекст шаблонов (аккаунты отключены — всегда гость)."""
    return {
        "active_path": request.url.path,
        "is_authenticated": False,
        "user_role": "",
        "user_name": "",
        "user_group": "",
        "user_id": None,
        "accounts_enabled": ACCOUNTS_ENABLED,
    }


def add_user_context(request: Request) -> dict:
    """Совместимость с шаблонами, которые передают контекст явно."""
    return _template_context(request)


templates = Jinja2Templates(
    directory=TEMPLATES_DIR,
    context_processors=[_template_context],
)


def _ru_date(value):
    """2026-11-08 → 08.11.2026"""
    if not value:
        return "—"
    try:
        return datetime.strptime(str(value), "%Y-%m-%d").strftime("%d.%m.%Y")
    except Exception:
        return value


def _filesize(value):
    """Размер файла в человекочитаемом виде."""
    try:
        size = int(value)
    except (TypeError, ValueError):
        return ""
    if size < 1024:
        return f"{size} Б"
    if size < 1024 * 1024:
        return f"{size / 1024:.0f} КБ"
    return f"{size / (1024 * 1024):.1f} МБ"


templates.env.filters["ru_date"] = _ru_date
templates.env.filters["filesize"] = _filesize


RU_MONTHS = {
    1: "января", 2: "февраля", 3: "марта", 4: "апреля", 5: "мая", 6: "июня",
    7: "июля", 8: "августа", 9: "сентября", 10: "октября", 11: "ноября",
    12: "декабря",
}
RU_MONTHS_BY_NAME = {name: num for num, name in RU_MONTHS.items()}


def _ru_long_date(value):
    """2026-12-01 → «01 декабря 2026» (без английских названий месяцев)."""
    try:
        d = datetime.strptime(str(value).strip(), "%Y-%m-%d")
    except Exception:
        return value
    return f"{d.day:02d} {RU_MONTHS[d.month]} {d.year}"


def _normalize_news_date(value):
    """
    Приводит дату новости к виду ДД.ММ.ГГГГ.
    Понимает: 2026-12-05, 5.12.2026, 05.12.2026, «5 декабря 2026».
    Если распознать не удалось — возвращает строку как есть.
    """
    if value is None:
        return ""
    s = str(value).strip()
    if not s:
        return ""

    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        return f"{m.group(3)}.{m.group(2)}.{m.group(1)}"

    m = re.match(r"^(\d{1,2})[.\-/](\d{1,2})[.\-/](\d{4})$", s)
    if m:
        return f"{int(m.group(1)):02d}.{int(m.group(2)):02d}.{m.group(3)}"

    m = re.match(r"^(\d{1,2})\s+([А-Яа-яЁё]+)\s+(\d{4})$", s)
    if m and m.group(2).lower() in RU_MONTHS_BY_NAME:
        month = RU_MONTHS_BY_NAME[m.group(2).lower()]
        return f"{int(m.group(1)):02d}.{month:02d}.{m.group(3)}"

    return s


Base.metadata.create_all(bind=engine)
ensure_seed_data(create_accounts=ACCOUNTS_ENABLED)


# ========== ОБРАБОТЧИКИ ОШИБОК ==========
def _error_page(request: Request, code: int, title: str, message: str):
    return templates.TemplateResponse(request, "error.html", {
        "request": request,
        "code": code,
        "title": title,
        "message": message,
    }, status_code=code)


@app.exception_handler(StarletteHTTPException)
async def http_error_handler(request: Request, exc: StarletteHTTPException):
    if exc.status_code == 404:
        return _error_page(request, 404, "Страница не найдена",
                           "Возможно, страница была перемещена или удалена. "
                           "Проверьте адрес или вернитесь на главную.")
    if exc.status_code == 403:
        return _error_page(request, 403, "Доступ закрыт",
                           "У вас нет прав для просмотра этой страницы.")
    return _error_page(request, exc.status_code, "Ошибка",
                       "Не удалось выполнить запрос. Попробуйте ещё раз.")


@app.exception_handler(Exception)
async def unhandled_error_handler(request: Request, exc: Exception):
    return _error_page(request, 500, "Внутренняя ошибка",
                       "Что-то пошло не так. Мы уже разбираемся — попробуйте обновить страницу.")


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# ========== ГЛАВНАЯ ==========
@app.get("/", response_class=HTMLResponse)
async def read_root(request: Request, db: Session = Depends(get_db)):
    news_items = db.query(models.News).order_by(models.News.id.desc()).limit(6).all()

    gallery = [img.image_url for img in
               db.query(models.NewsImage).order_by(models.NewsImage.id.desc()).limit(8).all()
               if img.image_url]
    videos = [item.video_url for item in
              db.query(models.News).filter(models.News.video_url.isnot(None))
              .order_by(models.News.id.desc()).limit(3).all()
              if item.video_url]

    return templates.TemplateResponse(request, "index.html", {
        "request": request,
        "news": news_items,
        "gallery": gallery,
        "videos": videos,
        "specialties": SPECIALTIES,
        **add_user_context(request),
    })


# ========== НОВОСТИ ==========
@app.get("/news/{news_id}", response_class=HTMLResponse)
async def read_news_item(request: Request, news_id: int, db: Session = Depends(get_db)):
    news_item = db.query(models.News).filter(models.News.id == news_id).first()
    if not news_item:
        raise HTTPException(status_code=404, detail="Новость не найдена")

    images = db.query(models.NewsImage).filter(models.NewsImage.news_id == news_id).all()
    documents = db.query(models.NewsDocument).filter(models.NewsDocument.news_id == news_id).all()
    other_news = (db.query(models.News).filter(models.News.id != news_id)
                  .order_by(models.News.id.desc()).limit(5).all())

    return templates.TemplateResponse(request, "news.html", {
        "request": request,
        "post": news_item,
        "images": images,
        "documents": documents,
        "other_news": other_news,
        **add_user_context(request),
    })


@app.get("/all_news", response_class=HTMLResponse)
def get_all_news(
    request: Request,
    page: int = 1,
    date: Optional[str] = Query(None),
    db: Session = Depends(get_db),
):
    per_page = 6
    query = db.query(models.News)

    if date:
        parts = date.split("-")
        date_dotted = f"{parts[2]}.{parts[1]}.{parts[0]}" if len(parts) == 3 else ""
        query = query.filter(
            or_(
                cast(models.News.date, String).like(f"%{date}%"),
                cast(models.News.date, String).like(f"%{date_dotted}%"),
            )
        )

    total_news = query.count()
    total_pages = (total_news + per_page - 1) // per_page
    news = query.offset((page - 1) * per_page).limit(per_page).all()

    return templates.TemplateResponse(request, "all_news.html", {
        "request": request,
        "news": news,
        "current_page": page,
        "total_pages": max(total_pages, 1),
        "selected_date": date,
        **add_user_context(request),
    })


@app.get("/api/news-dates")
def get_news_dates(db: Session = Depends(get_db)):
    news_items = db.query(models.News).all()
    dates = set()
    for item in news_items:
        if item.date:
            if hasattr(item.date, "strftime"):
                dates.add(item.date.strftime("%Y-%m-%d"))
            else:
                date_str = str(item.date).strip()
                parts = date_str.split(".")
                if len(parts) == 3:
                    dates.add(f"{parts[2]}-{parts[1]}-{parts[0]}")
                else:
                    dates.add(date_str)
    return {"dates": list(dates)}


# ========== СТАТИЧЕСКИЕ И ИНФОРМАЦИОННЫЕ СТРАНИЦЫ ==========
@app.get("/about", response_class=HTMLResponse)
async def get_about_page(request: Request):
    return templates.TemplateResponse(request, "about.html", {
        "request": request, **add_user_context(request)})


@app.get("/admission", response_class=HTMLResponse)
async def get_admission_page(request: Request):
    return templates.TemplateResponse(request, "admission.html", {
        "request": request,
        "plan": ADMISSION_PLAN,
        **add_user_context(request)})


@app.get("/students", response_class=HTMLResponse)
async def get_students_page(request: Request):
    return templates.TemplateResponse(request, "students.html", {
        "request": request, **add_user_context(request)})


@app.get("/info", response_class=HTMLResponse)
async def get_info_page(request: Request):
    return templates.TemplateResponse(request, "info.html", {
        "request": request, **add_user_context(request)})


@app.get("/contacts", response_class=HTMLResponse)
async def get_contacts_page(request: Request, sent: int = 0):
    return templates.TemplateResponse(request, "contacts.html", {
        "request": request,
        "success": bool(sent),
        **add_user_context(request)})


@app.post("/contacts")
async def post_contacts_page(
    request: Request,
    name: str = Form(...),
    contact: str = Form(...),
    message: str = Form(...),
    topic: str = Form(None),
    db: Session = Depends(get_db),
):
    db.add(models.FeedbackMessage(
        name=name.strip()[:120],
        contact=contact.strip()[:120],
        topic=(topic or "Другое")[:120],
        message=message.strip()[:4000],
    ))
    db.commit()
    # PRG: после отправки — редирект, чтобы F5 не создавал дубль
    return RedirectResponse(url="/contacts?sent=1#feedback", status_code=303)


@app.get("/apply", response_class=HTMLResponse)
async def get_apply_page(request: Request, sent: int = 0, err: str = None):
    open_specialties = [s for s in SPECIALTIES if s.get("admission_open")]
    errors = {
        "phone": "Проверьте ФИО и номер телефона — телефон должен содержать не менее 10 цифр.",
        "consent": "Для отправки заявки нужно согласие на обработку персональных данных.",
    }
    return templates.TemplateResponse(request, "apply.html", {
        "request": request,
        "success": bool(sent),
        "specialties": open_specialties,
        "error": errors.get(err or ""),
        **add_user_context(request)})


def _notify_application(app_id, fio, phone, specialty, email, comment):
    """Письмо в приёмную комиссию о новой заявке (если настроен SMTP)."""
    if not SMTP_HOST or not SMTP_TO:
        return
    import smtplib
    from email.message import EmailMessage

    message = EmailMessage()
    message["Subject"] = f"Заявка на поступление №{app_id}"
    message["From"] = SMTP_FROM or SMTP_USER or "noreply@localhost"
    message["To"] = SMTP_TO
    message.set_content(
        "Новая заявка с сайта\n\n"
        f"ФИО: {fio}\n"
        f"Телефон: {phone}\n"
        f"Специальность: {specialty}\n"
        f"Email: {email or '—'}\n"
        f"Комментарий: {comment or '—'}\n\n"
        "Статус заявки можно изменить в админ-панели: /admin → Заявки на поступление."
    )

    try:
        if SMTP_USE_SSL:
            server = smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, timeout=15)
        else:
            server = smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=15)
            server.starttls()
        with server:
            if SMTP_USER:
                server.login(SMTP_USER, SMTP_PASSWORD)
            server.send_message(message)
    except Exception:
        # Уведомление не должно ломать отправку заявки
        pass


@app.post("/apply")
async def post_application(
    request: Request,
    background_tasks: BackgroundTasks,
    fio: str = Form(...),
    phone: str = Form(...),
    specialty: str = Form(None),
    email: str = Form(None),
    comment: str = Form(None),
    consent: str = Form(None),
    website: str = Form(None),  # honeypot: заполняют только боты
    db: Session = Depends(get_db),
):
    # Скрытое поле заполнено — молча «принимаем», но ничего не сохраняем
    if website:
        return RedirectResponse(url="/apply?sent=1", status_code=303)

    digits = re.sub(r"\D", "", phone or "")
    if len(digits) < 10 or len((fio or "").strip()) < 3:
        return RedirectResponse(url="/apply?err=phone", status_code=303)
    if not consent:
        return RedirectResponse(url="/apply?err=consent", status_code=303)

    chosen = (specialty or "").strip()
    application = models.Application(
        fio=fio.strip()[:200],
        phone=phone.strip()[:60],
        email=(email or "").strip()[:120] or None,
        specialty=chosen[:200] or "Не указана",
        comment=(comment or "").strip()[:2000] or None,
        status="new",
    )
    db.add(application)
    db.commit()
    db.refresh(application)

    background_tasks.add_task(
        _notify_application,
        application.id, application.fio, application.phone,
        application.specialty, application.email, application.comment,
    )

    # PRG: после отправки — редирект, чтобы F5 не создавал дубль
    return RedirectResponse(url="/apply?sent=1", status_code=303)


@app.get("/specialties", response_class=HTMLResponse)
async def specialties_page(request: Request, item: str = None):
    current = SPECIALTIES[0]
    if item:
        for s in SPECIALTIES:
            if s["id"] == item:
                current = s
    return templates.TemplateResponse(request, "specialties.html", {
        "request": request,
        "current": current,
        "specialties": SPECIALTIES,
        **add_user_context(request),
    })


# ========== ДОКУМЕНТЫ ==========
@app.get("/documents", response_class=HTMLResponse)
async def documents_page(request: Request, category: Optional[str] = None,
                         db: Session = Depends(get_db)):
    query = db.query(models.DocumentFile)
    if category:
        query = query.filter(models.DocumentFile.category == category)
    docs = query.order_by(models.DocumentFile.order, models.DocumentFile.id).all()

    categories = [row[0] for row in
                  db.query(models.DocumentFile.category).distinct().all() if row[0]]

    grouped = {}
    for doc in docs:
        grouped.setdefault(doc.category or "Общие", []).append(doc)

    return templates.TemplateResponse(request, "documents.html", {
        "request": request,
        "documents": docs,
        "grouped": grouped,
        "categories": categories,
        "selected_category": category,
        **add_user_context(request),
    })


# ========== ГАЛЕРЕЯ ==========
@app.get("/gallery", response_class=HTMLResponse)
async def gallery_page(request: Request, db: Session = Depends(get_db)):
    images = [img for img in db.query(models.NewsImage).order_by(
        models.NewsImage.id.desc()).all() if img.image_url]
    covers = [item for item in db.query(models.News).filter(
        models.News.image_url.isnot(None)).order_by(models.News.id.desc()).all()]
    videos = [item for item in db.query(models.News).filter(
        models.News.video_url.isnot(None)).order_by(models.News.id.desc()).all()]

    news_map = {n.id: n for n in db.query(models.News).all()}

    return templates.TemplateResponse(request, "gallery.html", {
        "request": request,
        "images": images,
        "covers": covers,
        "videos": videos,
        "news_map": news_map,
        **add_user_context(request),
    })


# ========== ВНУТРЕННИЕ СТРАНИЦЫ (контент из app/content.py) ==========
def _make_page_view(slug: str, page: dict):
    async def view(request: Request):
        related = [
            {"slug": other_slug, "title": other["title"], "menu_title": other.get("menu_title")}
            for other_slug, other in PAGES.items()
            if other["parent"]["href"] == page["parent"]["href"] and other_slug != slug
        ]
        return templates.TemplateResponse(request, "info_page.html", {
            "request": request,
            "page": page,
            "related": related,
            **add_user_context(request),
        })
    return view


for _slug, _page in PAGES.items():
    app.add_api_route(
        f"/{_slug}",
        _make_page_view(_slug, _page),
        response_class=HTMLResponse,
        name=f"info_page_{_slug.replace('/', '_')}",
        methods=["GET"],
    )


# ========== РАСПИСАНИЕ (убрано с публичного сайта) ==========
# Сетка занятий групп с преподавателями и кабинетами не публикуется:
# доступ к ней имел любой посетитель. Данные в БД сохранены, шаблон лежит
# в app/templates/_disabled_accounts/schedule.html — легко вернуть.
@app.get("/schedule", include_in_schema=False)
async def schedule_page_redirect():
    return RedirectResponse(url="/students", status_code=301)


@app.get("/students/schedule", include_in_schema=False)
async def students_schedule_redirect():
    return RedirectResponse(url="/students", status_code=301)


# ========== АДМИНКА ==========
def _save_upload(file, subdir="news", prefix="file"):
    ext = file.filename.split(".")[-1] if "." in file.filename else "bin"
    filename = f"{prefix}_{uuid.uuid4().hex[:8]}.{ext}"
    filepath = os.path.join(STATIC_DIR, subdir, filename)
    os.makedirs(os.path.dirname(filepath), exist_ok=True)
    with open(filepath, "wb") as f:
        shutil.copyfileobj(file.file, f)
    return filename, filepath


class AdminAuth(AuthenticationBackend):
    """Вход в /admin по одному паролю (логин не нужен)."""

    def __init__(self):
        # Отдельная cookie для админки, чтобы не конфликтовать с основной сессией
        self.middlewares = [
            Middleware(SessionMiddleware,
                       secret_key=ADMIN_SECRET,
                       session_cookie="admin_session"),
        ]
        self.login_path = "/admin/login"

    async def login(self, request: Request) -> bool:
        form = await request.form()
        password = (form.get("password") or "").strip()
        if hmac.compare_digest(password, ADMIN_PASSWORD):
            request.session["admin_authenticated"] = True
            return True
        return False

    async def logout(self, request: Request):
        request.session.clear()
        return True

    async def authenticate(self, request: Request):
        if request.session.get("admin_authenticated"):
            return True
        return RedirectResponse("/admin/login", status_code=302)


class NewsAdmin(ModelView, model=models.News):
    name = "Новость"
    name_plural = "Новости"
    icon = "fa-solid fa-newspaper"
    column_list = [models.News.id, models.News.title, models.News.date]
    column_searchable_list = [models.News.title, models.News.description]
    column_labels = {
        "title": "Заголовок",
        "description": "Текст новости",
        "date": "Дата (ДД.ММ.ГГГГ)",
    }
    form_columns = ["title", "description", "date"]

    # Поля, которых нет в модели. Их обязательно надо убрать из data перед
    # сохранением, иначе sqladmin падает: 'NoneType' object has no attribute 'nullable'
    _EXTRA_FIELDS = ("date_picker", "image_file", "video_upload",
                     "gallery_files", "document_files", "video_order")

    async def scaffold_form(self, *args, **kwargs):
        from wtforms import FileField, StringField
        form_class = await super().scaffold_form(*args, **kwargs)

        # календарь: при выборе подставляет дату в текстовое поле в формате ДД.ММ.ГГГГ
        form_class.date_picker = StringField(
            "Или выберите в календаре",
            render_kw={
                "type": "date",
                "onchange": (
                    "var d=document.getElementById('date');"
                    "if(this.value&&d){var p=this.value.split('-');"
                    "d.value=p[2]+'.'+p[1]+'.'+p[0];}"
                ),
            },
        )
        form_class.image_file = FileField("Загрузить картинку (обложка)")
        form_class.video_upload = FileField("Загрузить видео файл")
        form_class.gallery_files = FileField(
            "Дополнительные фото (можно выбрать несколько)",
            render_kw={"multiple": True},
        )
        form_class.document_files = FileField(
            "Документы", render_kw={"multiple": True})
        form_class.video_order = StringField(
            "Порядковый номер видео", default="0",
            render_kw={"style": "width: 100%; padding: 8px;"})
        return form_class

    async def on_model_change(self, data, model, is_created, request):
        form_data = await request.form()

        # 1) Убираем из data поля, которых нет в таблице news
        for field_name in self._EXTRA_FIELDS:
            data.pop(field_name, None)

        # 2) Дата: если выбрали в календаре — она важнее текстового поля.
        #    Приводим к ДД.ММ.ГГГГ (on_model_change вызывается до применения data).
        picker_value = (form_data.get("date_picker") or "").strip()
        typed_value = (data.get("date") or "").strip()
        data["date"] = _normalize_news_date(picker_value or typed_value)

        # 3) Загрузки
        file = form_data.get("image_file")
        if file and hasattr(file, "filename") and file.filename:
            filename, _ = _save_upload(file, "news", "news")
            model.image_url = f"/static/news/{filename}"

        video_file = form_data.get("video_upload")
        if video_file and hasattr(video_file, "filename") and video_file.filename:
            filename, _ = _save_upload(video_file, os.path.join("news", "videos"), "video")
            model.video_url = f"/static/news/videos/{filename}"

        raw_order = form_data.get("video_order")
        model.video_order = int(raw_order) if raw_order and raw_order.isdigit() else 0

        self._pending_gallery = form_data.getlist("gallery_files")
        self._pending_documents = form_data.getlist("document_files")

    async def after_model_change(self, data, model, is_created, request):
        db = SessionLocal()
        try:
            for file in getattr(self, "_pending_gallery", []):
                if file and hasattr(file, "filename") and file.filename:
                    filename, _ = _save_upload(file, "news", "gallery")
                    db.add(models.NewsImage(
                        news_id=model.id, image_url=f"/static/news/{filename}"))

            for file in getattr(self, "_pending_documents", []):
                if file and hasattr(file, "filename") and file.filename:
                    ext = file.filename.split(".")[-1]
                    filename, _ = _save_upload(file, "news", "doc")
                    db.add(models.NewsDocument(
                        news_id=model.id,
                        file_name=file.filename,
                        file_url=f"/static/news/{filename}",
                    ))
            db.commit()
        except Exception:
            db.rollback()
        finally:
            db.close()
            self._pending_gallery = []
            self._pending_documents = []


class DocumentAdmin(ModelView, model=models.DocumentFile):
    name = "Документ"
    name_plural = "Документы"
    icon = "fa-solid fa-file-lines"
    column_list = [models.DocumentFile.id, models.DocumentFile.title,
                   models.DocumentFile.category, models.DocumentFile.file_url]
    column_searchable_list = [models.DocumentFile.title, models.DocumentFile.category]
    column_labels = {
        "title": "Название", "category": "Раздел", "file_url": "Файл",
        "description": "Описание", "order": "Порядок",
    }
    form_columns = ["title", "category", "description", "order"]

    async def scaffold_form(self, *args, **kwargs):
        from wtforms import FileField
        form_class = await super().scaffold_form(*args, **kwargs)
        form_class.file_upload = FileField("Файл документа (PDF, DOCX)")
        return form_class

    async def on_model_change(self, data, model, is_created, request):
        form_data = await request.form()
        # file_upload нет в таблице documents — убираем, иначе sqladmin падает
        data.pop("file_upload", None)

        file = form_data.get("file_upload")
        if file and hasattr(file, "filename") and file.filename:
            filename, filepath = _save_upload(file, "docs", "doc")
            model.file_name = file.filename
            model.file_url = f"/static/docs/{filename}"
            try:
                model.file_size = os.path.getsize(filepath)
            except OSError:
                model.file_size = None


class ScheduleAdmin(ModelView, model=models.Schedule):
    name = "Пара"
    name_plural = "Расписание"
    icon = "fa-solid fa-calendar-days"
    column_list = [models.Schedule.id, models.Schedule.group, models.Schedule.weekday,
                   models.Schedule.lesson_no, models.Schedule.subject]
    column_sortable_list = [models.Schedule.weekday, models.Schedule.lesson_no]
    form_columns = ["group", "weekday", "lesson_no", "subject", "teacher_name",
                    "room", "lesson_type"]
    column_labels = {
        "group": "Группа", "weekday": "День (1–6)", "lesson_no": "Пара (1–5)",
        "subject": "Предмет", "teacher_name": "Преподаватель",
        "room": "Кабинет", "lesson_type": "Тип занятия",
    }


class GroupAdmin(ModelView, model=models.Group):
    name = "Группа"
    name_plural = "Группы"
    icon = "fa-solid fa-users"
    column_list = [models.Group.id, models.Group.name, models.Group.specialty_id,
                   models.Group.course, models.Group.curator]
    form_columns = ["name", "specialty_id", "course", "curator", "students_count"]


class UserAdmin(ModelView, model=models.User):
    name = "Пользователь"
    name_plural = "Пользователи и учителя"
    icon = "fa-solid fa-user"
    column_list = [models.User.id, models.User.email, models.User.role,
                   models.User.is_active]
    column_labels = {
        "id": "ID", "email": "Email", "role": "Роль", "is_active": "Активен",
    }
    column_searchable_list = [models.User.email]
    form_columns = ["email", "role", "is_active"]
    form_args = {}
    column_default_sort = ("id", True)

    async def scaffold_form(self, *args, **kwargs):
        from wtforms import PasswordField
        form_class = await super().scaffold_form(*args, **kwargs)
        form_class.new_password = PasswordField(
            "Новый пароль (оставьте пустым, чтобы не менять)")
        return form_class

    async def on_model_change(self, data, model, is_created, request):
        from app.auth import hash_password
        form_data = await request.form()
        new_password = (form_data.get("new_password") or "").strip()
        if new_password:
            model.password_hash = hash_password(new_password)
        elif is_created and not model.password_hash:
            model.password_hash = hash_password("123456")


class GradeAdmin(ModelView, model=models.Grade):
    name = "Оценка"
    name_plural = "Оценки"
    icon = "fa-solid fa-star"
    column_list = [models.Grade.id, models.Grade.user, models.Grade.subject,
                   models.Grade.mark, models.Grade.date]
    column_labels = {
        "user": "Студент", "subject": "Предмет", "mark": "Оценка",
        "date": "Дата", "teacher_name": "Преподаватель", "comment": "Комментарий",
    }
    form_columns = ["user", "subject", "mark", "date", "teacher_name", "comment"]


class HomeworkAdmin(ModelView, model=models.Homework):
    name = "Домашнее задание"
    name_plural = "Домашние задания"
    icon = "fa-solid fa-book-open"
    column_list = [models.Homework.id, models.Homework.group, models.Homework.subject,
                   models.Homework.due_date]
    form_columns = ["group", "subject", "task", "due_date", "teacher_name"]


class ApplicationAdmin(ModelView, model=models.Application):
    name = "Заявка"
    name_plural = "Заявки на поступление"
    icon = "fa-solid fa-envelope-open-text"
    column_list = [models.Application.id, models.Application.fio,
                   models.Application.phone, models.Application.specialty,
                   models.Application.status, models.Application.created_at]
    column_searchable_list = [models.Application.fio, models.Application.phone,
                              models.Application.email, models.Application.specialty]
    column_default_sort = [("created_at", True)]
    column_labels = {
        "fio": "ФИО абитуриента",
        "phone": "Телефон",
        "email": "Email",
        "specialty": "Специальность",
        "comment": "Комментарий",
        "status": "Статус",
        "created_at": "Создана",
        "processed_at": "Обработана",
    }
    column_formatters = {
        models.Application.status: lambda m, a: {
            "new": "Новая",
            "processing": "В работе",
            "enrolled": "Зачислен",
            "rejected": "Отказ",
        }.get(m.status or "new", m.status),
    }
    can_create = False
    can_export = True
    form_columns = ["status", "comment"]

    async def on_model_change(self, data, model, is_created, request):
        # on_model_change вызывается ДО применения данных формы,
        # поэтому статус берём из data, а не из model
        new_status = data.get("status") or model.status
        if new_status and new_status != "new":
            model.processed_at = datetime.utcnow()
        else:
            model.processed_at = None


class FeedbackAdmin(ModelView, model=models.FeedbackMessage):
    name = "Обращение"
    name_plural = "Обращения с сайта"
    icon = "fa-solid fa-comments"
    column_list = [models.FeedbackMessage.id, models.FeedbackMessage.name,
                   models.FeedbackMessage.contact, models.FeedbackMessage.topic,
                   models.FeedbackMessage.created_at, models.FeedbackMessage.is_processed]
    can_create = False
    form_columns = ["name", "contact", "topic", "message", "is_processed"]


admin = Admin(
    app,
    engine,
    base_url="/admin",
    title="КТТО — панель управления",
    templates_dir=ADMIN_TEMPLATES_DIR,
    authentication_backend=AdminAuth(),
)

_admin_views = [NewsAdmin, DocumentAdmin, GroupAdmin,
                ApplicationAdmin, FeedbackAdmin]
if ACCOUNTS_ENABLED:
    _admin_views += [UserAdmin, GradeAdmin, HomeworkAdmin]

for _view in _admin_views:
    admin.add_view(_view)
