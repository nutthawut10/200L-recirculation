import mimetypes
import secrets

from datetime import date

from datetime import datetime

from datetime import timedelta

from decimal import Decimal

from io import BytesIO

from pathlib import Path

from urllib.parse import urlencode

from urllib.parse import urlparse

from itsdangerous import BadSignature

from itsdangerous import SignatureExpired

from itsdangerous import URLSafeTimedSerializer

from flask import Flask

from flask import abort

from flask import flash

from flask import jsonify

from flask import g

from flask import Response

from flask import redirect

from flask import render_template

from flask import request

from flask import send_file

from flask import session

from flask import stream_with_context

from flask import url_for

from werkzeug.exceptions import HTTPException

from sqlalchemy import case
from sqlalchemy import func
from sqlalchemy import or_
from sqlalchemy.orm import selectinload

from werkzeug.exceptions import RequestEntityTooLarge

from auth import EVENT_ROLE

from auth import LANE_BY_ID

from auth import LANES

from auth import PUBLIC_ROLES

from auth import ROLE_LABEL

from auth import ROLES

from auth import VIEW_OF

from auth import YARD_ROLES

from auth import can_attach_photo

from auth import can_count_opening

from auth import can_see_ticket

from auth import field_roles

from auth import hash_password

from auth import pages_for

from auth import password_ok

from auth import ticket_action_error

from auth import ticket_viewer

from config import COOKIE_SECURE
from config import FLASK_DEBUG
from config import SECRET_KEY

from db import Session

from db import ensure_schema

from models import AuditLog

from models import Notification

from models import Ticket

from models import TicketPhoto

from models import OpeningBatch

from models import OpeningLine

from models import SlipCapture

from models import UploadBatch

from models import User

from parser import parse_workbook

from parser import read_sheet_grid

from services import ACTION_LABEL

from services import AUDIT_LABEL

from services import DISPATCH_LABEL

from services import DRUM_LABEL

from services import STATIC

from services import STEP_LABEL

from services import STEP_ROLE

from services import STEPS

from services import STORAGE

from services import compare_sheet

from services import apply_field_action

from services import apply_ticket_action

from services import analyze_steps

from services import build_analytics

from services import build_insights

from services import build_return_loop

from services import build_company_board

from services import build_report

from services import customer_board

from services import delete_batch

from services import revise_batch

from services import ensure_guide_images

from services import filtered_tickets

from services import follow_ticket

from services import opening_map

from services import adopt_named_branches
from services import branches_for
from services import branch_key
from services import branch_of
from services import ensure_branch
from services import ticket_step_spans
from services import build_step_sla_board
from services import morning_digest
from services import aging_board
from services import open_mismatches
from services import record_mismatch
from services import ensure_time_rules
from services import time_rule_view
from services import save_time_rules
from services import load_sla
from services import load_route_bands
from services import route_band
from services import field_card_marks
from services import admin_update_ticket
from services import admin_update_event
from services import admin_update_opening
from services import admin_update_lock
from services import admin_update_line
from services import return_unreleased_to_sale

from services import previous_filters

from services import report_summary

from services import report_workbook

from services import resolve_range

from services import delete_opening_batch

from services import ingest_file

from services import ingest_opening

from services import plant_for

from services import OPENING_DIR

from services import ledger

from services import line_query

from services import narrate

from services import notify_admins

from services import notify_import

from services import notify_users

from services import qty_text

from services import thai_day

from services import build_statement

from services import close_period

from services import latest_lock

from services import recent_audits

from services import save_opening

from services import write_audit

from services import MEDIA_FILE_LIMIT
from services import SLIP_FILE_LIMIT
from services import prepare_upload
from services import save_photo

from services import delete_photo

from services import seed_samples

from services import ship_label

PER_PAGE = 25
EXCEL_LIMIT = 40 * 1024 * 1024

def _client_ip():
    return (request.remote_addr or "")[:64]


def _audit(action, target, note="", entity="", entity_id="", href="", user=None):
    person = user if user is not None else getattr(g, "user", None)
    write_audit(
        g.db,
        person.display_name if person else "",
        person.role if person else "",
        action,
        target,
        note,
        user_id=person.id if person else None,
        entity=entity,
        entity_id=entity_id,
        href=href,
        ip=_client_ip(),
    )


def create_app():
    mimetypes.add_type('image/webp', '.webp')
    mimetypes.add_type('video/mp4', '.mp4')
    mimetypes.add_type('video/webm', '.webm')
    mimetypes.add_type('video/quicktime', '.mov')
    app = Flask(__name__)
    app.config['SECRET_KEY'] = SECRET_KEY
    app.config['MAX_CONTENT_LENGTH'] = 84 * 1024 * 1024
    app.config['PERMANENT_SESSION_LIFETIME'] = timedelta(days=30)
    app.config['SESSION_REFRESH_EACH_REQUEST'] = False
    app.config['SESSION_COOKIE_NAME'] = 'drum200l_session'
    app.config['SESSION_COOKIE_HTTPONLY'] = True
    app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'
    app.config['SESSION_COOKIE_SECURE'] = COOKIE_SECURE
    app.config['SCHEMA_ADDED'] = ensure_schema()
    ensure_guide_images()
    starter = Session()
    try:
        changed = return_unreleased_to_sale(starter)
        changed = adopt_named_branches(starter) or changed
        changed = ensure_time_rules(starter) or changed
        if changed:
            starter.commit()
        else:
            starter.rollback()
    finally:
        starter.close()
    def open_db():
        if (request.endpoint == 'static'):
            return None
        g.db = Session()
        return None
    open_db = (app.before_request)(open_db)
    def attach_user():
        g.user = None
        g.drop_login = False
        if (not (request.endpoint == 'static')):
            if ('db' not in g):
                return None
        else:
            return None
        user_id = ((session.get)('user_id') or _read_remember())
        if (not user_id):
            return None
        user = (g.db).get(User, user_id)
        if user:
            if user.active:
                g.user = user
                if session.get('user_id') != user.id:
                    session['user_id'] = user.id
                session.permanent = bool(session.get('remember', True))
                return None
        (session.pop)('user_id', None)
        g.drop_login = True
        return None
    attach_user = (app.before_request)(attach_user)
    def require_login():
        if (not (request.endpoint in frozenset({'visit', 'visit_post', 'visit_photo', 'visit_photo_delete', 'register', 'static', 'login'}))):
            if (request.endpoint is None):
                return None
        else:
            return None
        if (g.user is not None):
            return None
        target = None
        if (request.method == 'GET'):
            target = safe_local(((request.full_path)[:-1] if (request.full_path).endswith('?') else request.full_path))
        else:
            target = _same_site_path(request.referrer)
        return redirect(url_for('login', next=target))
    require_login = (app.before_request)(require_login)
    def keep_login(response):
        if (request.endpoint == 'static'):
            return response
        is_secure = COOKIE_SECURE or request.is_secure
        if getattr(g, 'drop_login', False):
            response.delete_cookie('drum200l', path='/', samesite='Lax')
            return response
        user = getattr(g, 'user', None)
        if (user is not None):
            if session.get('remember', True):
                response.set_cookie('drum200l', (_remember_serializer()).dumps(user.id), max_age=2592000, httponly=True, secure=is_secure, samesite='Lax', path='/')
            else:
                response.delete_cookie('drum200l', path='/', samesite='Lax')
        return response
    keep_login = (app.after_request)(keep_login)

    def security_headers(response):
        response.headers.setdefault('X-Content-Type-Options', 'nosniff')
        response.headers.setdefault('X-Frame-Options', 'SAMEORIGIN')
        response.headers.setdefault('Referrer-Policy', 'strict-origin-when-cross-origin')
        response.headers.setdefault('Permissions-Policy', 'camera=(self), microphone=(), geolocation=()')
        return response
    security_headers = (app.after_request)(security_headers)
    def close_db(exc):
        db = (g.pop)('db', None)
        if (db is None):
            return None
        if exc:
            db.rollback()
        db.close()
        return None
    close_db = (app.teardown_request)(close_db)
    def inject():
        latest = None
        if ('db' in g):
            latest = (g.db).query(UploadBatch).filter_by(is_latest=True).first()
        endpoint = (request.endpoint or '')
        nav_map = {**{'dashboard': 'dashboard', 'today': 'today', 'insights': 'insights', 'report': 'report', 'report_export': 'report', 'flow': 'flow', 'tickets': 'tickets', 'ticket_detail': 'tickets', 'ticket_sheet': 'tickets', 'field_board': 'field', 'field_release': 'field', 'field_run': 'field', 'field_job': 'field', 'stock': 'stock', 'stock_detail': 'stock', 'stock_aging': 'stock', 'stock_statement': 'stock', 'stock_lock': 'stock', 'stock_opening': 'stock', 'openings': 'opening', 'openings_post': 'opening', 'openings_delete': 'opening', 'openings_file': 'opening', 'ticket_slip': 'tickets', 'ticket_plate': 'tickets', 'search': 'search', 'outside': 'data'}, **{'outside_promote': 'data', 'data_table': 'data', 'data_edit': 'data', 'data_delete': 'data', 'excel_sheet': 'data', 'upload': 'data', 'upload_post': 'data', 'upload_delete': 'data', 'upload_file': 'data', 'guide': 'guide', 'users': 'users', 'sla_settings': 'users', 'admin_transactions': 'tx', 'account': 'account', 'login': 'login', 'register': 'register', 'notifications': 'notifications', 'notification_open': 'notifications', 'notifications_read': 'notifications', 'audit': 'audit'}}
        user = getattr(g, 'user', None)
        notice_count = 0
        if user and ('db' in g):
            from services import live_notice_count
            notice_count = live_notice_count(g.db, user.id)
        return {**{'latest_batch': latest, 'user': user, 'show': (pages_for(user) if user else {}), 'role_label': ROLE_LABEL, 'yard_roles': field_roles(user), 'nav': nav_map.get(endpoint, ''), 'csrf': csrf_token(), 'steps': STEPS, 'drum_label': DRUM_LABEL, 'ship_label': ship_label, 'step_label': STEP_LABEL, 'step_role': STEP_ROLE, 'action_label': ACTION_LABEL, 'dispatch_label': DISPATCH_LABEL, 'page_href': page_href, 'pager_href': pager_href, 'page_window': page_window}, **{'page_bounds': page_bounds, 'href_with': href_with, 'queue_count': _queue_count(), 'notice_count': notice_count, 'audit_label': AUDIT_LABEL}}
    inject = (app.context_processor)(inject)
    def qty_filter(value):
        return qty_text(value)
    qty_filter = (app.template_filter('qty'))(qty_filter)
    def day_filter(value):
        return thai_day(value)
    day_filter = (app.template_filter('day'))(day_filter)
    def missing(_error):
        return (render_template('error.html', title='ไม่พบหน้านี้', message='ไม่มีหน้านี้อยู่ในระบบ'), 404)
    missing = (app.errorhandler(404))(missing)
    def forbidden(_error):
        return (render_template('error.html', title='ไม่มีสิทธิ์', message='บัญชีนี้เปิดหน้านี้ไม่ได้'), 403)
    forbidden = (app.errorhandler(403))(forbidden)
    def csrf_expired(_error):
        accept = request.headers.get('Accept') or ''
        if ('application/x-ndjson' in accept):
            return _import_events([{'step': 'error', 'message': 'หน้านี้หมดอายุแล้ว รีเฟรชแล้วเลือกไฟล์อีกครั้ง'}])
        if ('application/json' in accept) or (request.path or '').endswith(('/slip', '/plate')):
            return jsonify({'message': 'หน้านี้หมดอายุแล้ว รีเฟรชแล้วลองใหม่'}), 400
        flash('หน้านี้หมดอายุแล้ว ลองเข้าสู่ระบบอีกครั้ง', 'error')
        nxt = safe_local(((request.form).get('next') or (request.args).get('next')))
        if (request.endpoint == 'login'):
            if nxt:
                return redirect(url_for('login', next=nxt))
            return redirect(url_for('login'))
        if (g.user is None):
            if nxt:
                return redirect(url_for('login', next=nxt))
            return redirect(url_for('login'))
        return redirect(request.path)
    csrf_expired = (app.errorhandler(CsrfError))(csrf_expired)
    def bad_request(_error):
        return (render_template('error.html', title='เปิดหน้านี้ไม่ได้', message='คำขอไม่ถูกต้อง กลับไปเข้าสู่ระบบแล้วลองใหม่'), 400)
    bad_request = (app.errorhandler(400))(bad_request)
    def server_error(error):
        db = getattr(g, 'db', None)
        if db is not None:
            db.rollback()
        app.logger.exception('Unhandled server error: %s', error)
        accept = request.headers.get('Accept') or ''
        if 'application/x-ndjson' in accept:
            return (_import_events([{'step': 'error', 'message': 'ระบบขัดข้องชั่วคราว ลองใหม่อีกครั้ง'}]), 500)
        if 'application/json' in accept or (request.path or '').endswith(('/slip', '/plate')):
            return jsonify({'message': 'ระบบขัดข้องชั่วคราว ลองใหม่อีกครั้ง'}), 500
        return (render_template('error.html', title='ระบบขัดข้อง', message='เกิดข้อผิดพลาดชั่วคราว กรุณาลองใหม่อีกครั้ง'), 500)
    server_error = (app.errorhandler(500))(server_error)
    def login():
        nxt = safe_local((request.values).get('next'))
        username = ''
        remember = True
        if g.user:
            return redirect((nxt or url_for('home')))
        if (request.method == 'POST'):
            check_csrf()
            username = ((request.form).get('username') or '').strip().lower()[:40]
            remember = ((request.form).get('remember') == '1')
            user = (g.db).query(User).filter_by(username=username).first()
            password = ((request.form).get('password') or '')
            if ((not user) or (not password_ok(user, password))):
                if user:
                    _audit('login-fail', username, 'รหัสผ่านไม่ตรง', entity='user', entity_id=user.id, user=user)
                else:
                    _audit('login-fail', username, 'ไม่พบบัญชี')
                (g.db).commit()
                flash('ชื่อผู้ใช้หรือรหัสผ่านไม่ถูกต้อง', 'error')
            elif (not user.active):
                _audit('login-blocked', username, 'บัญชียังไม่เปิดใช้', entity='user', entity_id=user.id, user=user)
                (g.db).commit()
                flash('บัญชียังไม่เปิดใช้ รอผู้ดูแลอนุมัติ', 'error')
            else:
                _audit('login', user.display_name, entity='user', entity_id=user.id, href='/account', user=user)
                (g.db).commit()
                (session.clear)()
                session['user_id'] = user.id
                session['csrf'] = (secrets.token_hex)(16)
                session['remember'] = remember
                session.permanent = remember
                g.user = user
                return redirect((nxt or url_for('home')))
        return render_template('login.html', title='เข้าสู่ระบบ', next_url=nxt, has_users=((g.db).query(User.id).first() is not None), username=username, remember=remember)
    login = (app.route('/login', methods=['GET', 'POST']))(login)
    def register():
        if g.user:
            return redirect(url_for('home'))
        first = ((g.db).query(User.id).first() is None)
        if (request.method == 'POST'):
            check_csrf()
            error, user = _new_user(request.form, public=(not first), first_admin=first)
            if error:
                flash(error, 'error')
                role = ((request.form).get('role') or 'customer').strip()
                if (role not in {'customer', 'ship'}):
                    role = 'customer'
                draft = {'display_name': ((request.form).get('display_name') or '').strip()[:80], 'username': ((request.form).get('username') or '').strip().lower()[:40], 'role': role}
                return render_template('register.html', title='สมัครใช้', first_admin=first, draft=draft)
            (g.db).add(user)
            (g.db).flush()
            _audit('register', user.username, f"{(user.display_name)} · {(user.role)} · {('เปิดใช้ทันที' if user.active else 'รอเปิดใช้')}", entity='user', entity_id=user.id, href='/users')
            if (not user.active):
                notify_admins(g.db, 'มีคนสมัครใหม่', f"{(user.display_name)} รอเปิดใช้งาน", '/users')
            (g.db).commit()
            if first:
                (session.clear)()
                session['user_id'] = user.id
                session['csrf'] = (secrets.token_hex)(16)
                session.permanent = True
                g.user = user
                flash('สร้างผู้ดูแลคนแรกแล้ว', 'ok')
                return redirect(url_for('home'))
            flash('สมัครแล้ว รอผู้ดูแลเปิดใช้งานก่อนเข้าสู่ระบบ', 'ok')
            return redirect(url_for('login'))
        return render_template('register.html', title='สมัครใช้', first_admin=first, draft={'display_name': '', 'username': '', 'role': 'customer'})

    register = (app.route('/register', methods=['GET', 'POST']))(register)
    def logout():
        check_csrf()
        if g.user:
            _audit('logout', g.user.display_name, entity='user', entity_id=g.user.id)
            (g.db).commit()
        (session.clear)()
        g.user = None
        g.drop_login = True
        return redirect(url_for('login'))
    logout = (app.post('/logout'))(logout)
    def home():
        return redirect(_landing(g.user))
    home = (app.get('/home'))(home)
    def today():
        role = (g.user).role
        day = (datetime.now)().date()
        scoped = _scope_tickets((g.db).query(Ticket))
        send = (Ticket.dispatch == 'send')
        still = (Ticket.status != 'closed')

        seek = ((request.args.get('q') or '').strip())[:80]
        late_only = (request.args.get('late') == '1')

        def bucket(title, hint, tone, *clauses):
            listed = scoped.filter(*clauses)
            if late_only:
                listed = listed.filter(Ticket.delivery_date.isnot(None), (Ticket.delivery_date < day))
            if seek:
                like = f"%{seek}%"
                listed = listed.filter(or_(Ticket.customer_name.like(like), Ticket.ticket_no.like(like), Ticket.bp_code.like(like), Ticket.plate.like(like), Ticket.admin_note.like(like), Ticket.province.like(like), Ticket.order_raw.like(like)))
            base = listed.order_by(None)
            rows = listed.order_by(Ticket.delivery_date.asc(), Ticket.id.asc()).limit(24).all()
            return {'title': title, 'hint': hint, 'tone': tone, 'total': base.count(), 'drums': (base.with_entities(func.coalesce(func.sum(Ticket.sent_qty), 0)).scalar() or 0), 'late': base.filter(Ticket.delivery_date.isnot(None), (Ticket.delivery_date < day)).count(), 'rows': rows}
        groups = []
        if (role in {'sale', 'admin'}):
            groups.append(bucket('เลยวันส่ง ยังไม่ส่งต่อคลัง', 'ฝ่ายขายต้องกดส่งต่อ หรือระงับพร้อมเหตุผล', 'late', (Ticket.step <= 2), send, still, Ticket.delivery_date.isnot(None), (Ticket.delivery_date < day)))
            groups.append(bucket('ถึงวันส่งวันนี้', 'แผนที่วันส่งคือวันนี้ และยังอยู่ที่ฝ่ายขาย', 'today', (Ticket.step <= 2), send, still, (Ticket.delivery_date == day)))
            groups.append(bucket('รอรับทราบปิดงาน', 'คลังรับคืนแล้ว รอฝ่ายขายกดรับทราบ', 'ack', (Ticket.step == 7), still))
        if (role in {'sc', 'admin'}):
            groups.append(bucket('คลังต้องตรวจก่อนจ่าย', 'ถึงวันส่งแล้ว หรือไม่ระบุวัน และยังไม่ยืนยันจ่าย', 'out', (Ticket.step == 3), send, still, or_(Ticket.delivery_date.is_(None), (Ticket.delivery_date <= day))))
            groups.append(bucket('คลังต้องรับถังคืน', 'คนขับและลูกค้าบันทึกแล้ว รอคลังรับยอด', 'in', (Ticket.step == 6), send, still))
        if (role == 'ship'):
            groups.append(bucket('เที่ยวที่ต้องบันทึกวันนี้', 'ถึงวันส่งแล้ว และยังอยู่คิวคนขับ', 'drive', (Ticket.step == 4), send, still, or_(Ticket.delivery_date.is_(None), (Ticket.delivery_date <= day))))
        balance = None
        card_name = ''
        if (role == 'customer'):
            groups.append(bucket('รอฉันตรวจรับ', 'เที่ยวที่ถึงคิวลูกค้า', 'customer', (Ticket.step == 5), send, still))
            groups.append(bucket('ถังที่ยังไม่ปิดวง', 'ส่งออกไปแล้ว และยังไม่ถึงคิวฉัน หรือยังไม่ปิดงาน', 'open', (Ticket.step >= 3), (Ticket.step <= 7), (Ticket.step != 5), send, still))
            if (g.user).bp_code:
                card = ledger(g.db, (g.user).bp_code)
                balance = card.get('balance')
                card_name = (card.get('name') or (g.user).bp_code)
        def row_href(ticket):
            if (role == 'ship'):
                return url_for('field_job', ticket_id=ticket.id, role='driver')
            if (role == 'customer'):
                return url_for('field_job', ticket_id=ticket.id, role='customer')
            if ((role == 'sc') and (ticket.step == 3)):
                return url_for('field_job', ticket_id=ticket.id, role='out')
            if ((role == 'sc') and (ticket.step == 6)):
                return url_for('field_job', ticket_id=ticket.id, role='in')
            return url_for('ticket_detail', ticket_id=ticket.id)
        shown = [group for group in groups if (group['total'] or not (seek or late_only))]
        stats = {'trips': sum((group['total'] for group in groups)), 'drums': sum(((group['drums'] or 0) for group in groups), 0), 'late': sum((group['late'] for group in groups))}
        return render_template('today.html', title='งานวันนี้', day=day, groups=shown, row_href=row_href, balance=balance, card_name=card_name, seek=seek, late_only=late_only, stats=stats)
    today = (app.get('/today'))(today)
    def account():
        return render_template('account.html', title='บัญชีของฉัน')
    account = (app.get('/account'))(account)
    def account_post():
        check_csrf()
        current = ((request.form).get('current') or '')
        new = ((request.form).get('password') or '')
        again = ((request.form).get('again') or '')
        if (not password_ok(g.user, current)):
            flash('รหัสผ่านเดิมไม่ถูกต้อง', 'error')
        else:
            if _password_problem(new, again):
                flash(_password_problem(new, again), 'error')
            else:
                g.user.password_hash = hash_password(new)
                _audit('password', g.user.username, 'เปลี่ยนรหัสผ่านของตัวเอง', entity='user', entity_id=g.user.id, href='/account')
                (g.db).commit()
                flash('เปลี่ยนรหัสผ่านแล้ว', 'ok')
        return redirect(url_for('account'))
    account_post = (app.post('/account'))(account_post)
    def users():
        _allow('admin')
        listing = _member_listing()
        customers = _customer_choices()
        return render_template('users.html', title='ผู้ใช้', rows=listing['rows'], customers=customers, names=dict(customers), roles=ROLES, q=listing['q'], role=listing['role'], page=listing['page'], pages=listing['pages'], total=listing['total'], start=listing['start'], end=listing['end'], prev_url=listing['prev_url'], next_url=listing['next_url'], page_links=listing['page_links'])
    users = (app.get('/users'))(users)
    def users_post():
        _allow('admin')
        check_csrf()
        error, user = _new_user(request.form, public=False, first_admin=False)
        if error:
            flash(error, 'error')
            return _users_redirect()
        user.active = True
        if (user.role == 'customer'):
            raw = ((request.form).get('bp_code') or '').strip()
            user.bp_code = _clean_bp(raw)
            if raw:
                if (not user.bp_code):
                    flash('ไม่พบรหัสลูกค้านี้ จึงยังไม่ผูกบัตร', 'error')
        (g.db).add(user)
        (g.db).flush()
        _audit('user-add', user.username, f"{(user.display_name)} · {(user.role)}" + (f" · {(user.bp_code)}" if user.bp_code else ''), entity='user', entity_id=user.id, href='/users')
        (g.db).commit()
        flash('เพิ่มผู้ใช้แล้ว บัญชีนี้เข้าสู่ระบบได้ทันที', 'ok')
        return _users_redirect()
    users_post = (app.post('/users'))(users_post)
    def users_update(user_id):
        _allow('admin')
        check_csrf()
        person = (g.db).get(User, user_id)
        if (not person):
            abort(404)
        before = (person.display_name, person.username, person.role, person.active, person.bp_code)
        was_active = person.active
        error = _apply_member(person, request.form)
        if error:
            (g.db).rollback()
            flash(error, 'error')
            return _users_redirect()
        after = (person.display_name, person.username, person.role, person.active, person.bp_code)
        changes = []
        for label, old, new in zip(('ชื่อ', 'ผู้ใช้', 'บทบาท', 'สถานะ', 'ลูกค้า'), before, after):
            if old != new:
                changes.append(f"{label} {(old or '—')} → {(new or '—')}")
        if ((request.form).get('password') or '').strip():
            changes.append('ตั้งรหัสผ่านใหม่')
        _audit('user-update', person.username, (' · '.join(changes) or 'ไม่มีการเปลี่ยนข้อมูลที่แสดง'), entity='user', entity_id=person.id, href='/users')
        if (not was_active) and person.active:
            notify_users(g.db, [person], 'บัญชีเปิดใช้แล้ว', 'เข้าสู่ระบบได้แล้ว', '/login', kind='user')
        (g.db).commit()
        flash('บันทึกผู้ใช้แล้ว', 'ok')
        return _users_redirect()
    users_update = (app.post('/users/<int:user_id>'))(users_update)
    def users_delete(user_id):
        _allow('admin')
        check_csrf()
        person = (g.db).get(User, user_id)
        if (not person):
            abort(404)
        if (person.id == (g.user).id):
            flash('ลบบัญชีของตัวเองไม่ได้', 'error')
            return _users_redirect()
        if ((request.form).get('confirm') != 'yes'):
            flash('ติ๊กยืนยันก่อนลบ', 'error')
            return _users_redirect()
        if (person.role == 'admin'):
            if (_other_admins(person.id) < 1):
                flash('ต้องเหลือผู้ดูแลอย่างน้อยหนึ่งคน', 'error')
                return _users_redirect()
        _audit('user-delete', person.username, f"{(person.display_name)} · {(person.role)}", entity='user', entity_id=person.id, href='/users')
        (g.db).delete(person)
        (g.db).commit()
        flash('ลบผู้ใช้แล้ว', 'ok')
        return _users_redirect()
    users_delete = (app.post('/users/<int:user_id>/delete'))(users_delete)
    def too_large(_error):
        path = request.path or ''
        media = path.endswith('/photo') or path.endswith('/slip') or path.endswith('/plate')
        message = 'รวมไฟล์ใหญ่เกิน 80 MB' if media else 'ไฟล์ใหญ่เกิน 40 MB'
        accept = request.headers.get('Accept') or ''
        if ('application/x-ndjson' in accept):
            return (_import_events([{'step': 'error', 'message': 'ไฟล์ใหญ่เกิน 40 MB'}]), 413)
        if media and ('application/json' in accept or path.endswith('/slip') or path.endswith('/plate')):
            return jsonify({'message': message}), 413
        flash(message, 'error')
        target = _same_site_path(request.referrer)
        if target:
            return redirect(target)
        person = getattr(g, 'user', None)
        if person:
            if (person.role in frozenset({'admin', 'sale'})):
                return redirect(url_for('upload'))
        if person:
            return redirect(url_for('field_board'))
        return redirect(url_for('login'))
    too_large = (app.errorhandler(RequestEntityTooLarge))(too_large)
    def dashboard():
        if ((g.user).role in frozenset({'ship', 'customer'})):
            return redirect(url_for('field_board'))
        filters = _apply_range(parse_filters(request.args))
        current_tickets = (filtered_tickets(g.db, filters)).all()
        openings = opening_map(g.db)
        analytics = build_analytics(g.db, filters, tickets=current_tickets, openings=openings)
        issues = _actionable(build_insights(g.db, filters, tickets=current_tickets, openings=openings))
        earlier = previous_filters(filters)
        previous = (build_analytics(g.db, earlier, openings=openings) if earlier else None)
        analysis = analyze_steps(current_tickets, openings, (date.today)())
        provinces, families, batches = _options()
        orders_mode = bool(filters['bp'])
        roster_source = (analytics['orders'] if orders_mode else analytics['customers'])
        roster_rest = roster_source[200:]
        roster_head = roster_source[:200]
        chart = {'mode': ('orders' if orders_mode else 'customers'), 'trend': analytics['trend'], 'bars': (analytics['orders'] if orders_mode else (analytics['customers'])[:12]), 'roster': [_yard_item(row, orders_mode) for row in roster_head], 'roster_total': len(roster_source), 'provinces': (analytics['provinces'])[:8], 'families': analytics['families'], 'location': analytics['location'], 'steps': [{'step': row['step'], 'label': f"{(row['step'])} {(row['label'])}", 'here': row['here'], 'qty': row['qty']} for row in analysis['steps']]}
        if roster_rest:
            chart['roster_tail'] = {'count': len(roster_rest), 'sent': sum((row['sent'] for row in (roster_rest))), 'returned': sum((row['returned'] for row in (roster_rest))), 'still_out': sum((row['still_out'] for row in (roster_rest))), 'waiting': sum((row['waiting'] for row in (roster_rest)))}
        def finding_count(title):
            total = 0
            for step in analysis['steps']:
                for finding in step['findings']:
                    if (not (finding['title'] == title)):
                        continue
                    total = (total + finding['count'])
            return total
        def step_href(step):
            args = {'step': step, 'range': (filters['range'] or None), 'date_from': ((filters['date_from']).isoformat() if filters['date_from'] else None), 'date_to': ((filters['date_to']).isoformat() if filters['date_to'] else None), 'province': (filters['province'] or None), 'family': (filters['family'] or None), 'bp': (filters['bp'] or None), 'batch': (None if (filters['batch'] in ('', 'all')) else filters['batch']), 'drum': (None if (filters['drum'] in ('', 'recirc')) else filters['drum']), 'q': (filters['q'] or None)}
            return url_for('tickets', **{key: value for key, value in args.items() if value})
        compare = None
        if previous:
            if earlier:
                current_sent = Decimal(str((analytics['kpis'])['sent']))
                previous_sent = Decimal(str((previous['kpis'])['sent']))
                delta = (current_sent - previous_sent)
                if (delta > 0):
                    change = f'ช่วงนี้มากกว่า {(qty_text(delta))} ถัง'
                else:
                    if (delta < 0):
                        change = f'ช่วงนี้น้อยกว่า {(qty_text((-delta)))} ถัง'
                    else:
                        change = 'ช่วงนี้ส่งเท่ากัน'
                compare = {'prev': qty_text(previous_sent), 'change': change}
        queue = [{'label': 'เลยวันส่งแล้วยังอยู่ฝ่ายขาย', 'count': finding_count('เลยวันส่งแล้วยังอยู่ฝ่ายขาย'), 'href': step_href(1)}, {'label': 'ถึงคิวคลังวันนี้ ยังไม่ยืนยันจ่าย', 'count': finding_count('ถึงคิวคลังวันนี้ ยังไม่ยืนยันจ่าย'), 'href': step_href(3)}, {'label': 'เลยวันส่งแล้วคนขับยังไม่บันทึกรับคืน', 'count': finding_count('พขร.ยังไม่บันทึกที่ลูกค้า'), 'href': step_href(4)}]
        spots = {'waiting': 'รอกรอก', 'still_out': 'อยู่ที่ลูกค้า', 'returned': 'รับกลับคลัง', 'reject': 'ตีคืนเต็มถัง'}
        if filters['bp']:
            filters['bp_name'] = ((g.db).query(Ticket.customer_name).filter(Ticket.bp_code == filters['bp']).limit(1).scalar() or filters['bp'])
        day_drill = (filters['date_from'] and (filters['date_from'] == filters['date_to']))
        focused = bool((filters.get('spot') or filters['bp'] or filters['province'] or filters['family'] or day_drill))
        drill = None
        if focused:
            from services import drums_left
            listed = _scope_tickets(filtered_tickets(g.db, filters))
            bits = [bit for bit in (filters['family'], filters['province'], spots.get(filters.get('spot') or ''), filters.get('bp_name'), ((filters['date_from']).strftime('%d/%m/%Y') if day_drill else '')) if bit]
            kept = {key: value for key, value in (request.args).to_dict(flat=True).items() if (key in {'range', 'date_from', 'date_to', 'province', 'family', 'bp', 'batch', 'drum', 'spot', 'q'} and value)}
            drill = {'title': (' · '.join(bits) or 'จุดที่เลือก'), 'total': (listed.order_by(None)).count(), 'rows': [{'href': url_for('ticket_detail', ticket_id=ticket.id), 'customer': (ticket.customer_name or 'ไม่ระบุลูกค้า'), 'no': ticket.ticket_no, 'date': ticket.delivery_date, 'province': (ticket.province or ''), 'sent': ticket.sent_qty, 'returned': ticket.returned_qty, 'left': drums_left(ticket), 'step': ticket.step} for ticket in (listed.limit(30)).all()], 'more': url_for('tickets', **kept)}
        return render_template('dashboard.html', title='สรุป', filters=filters, analytics=analytics, previous=previous, earlier=earlier, analysis=analysis, issues=issues, chart=chart, provinces=provinces, families=families, batches=batches, crumbs=crumbs(filters), narrative=narrate(analytics, issues), compare=compare, queue=queue, digest=morning_digest(g.db), drill=drill)
    dashboard = (app.get('/'))(dashboard)
    def insights():
        _allow('admin', 'sale', 'sc')
        filters = _apply_range(parse_filters(request.args))
        issues = _actionable(build_insights(g.db, filters))
        sev = request.args.get('sev') if request.args.get('sev') in {'medium', 'low', 'high'} else ''
        provinces, families, batches = _options()
        loop_view = request.args.get('loop') if request.args.get('loop') in {'step', 'person', 'customer'} else 'step'
        focus = (request.args.get('focus') or '').strip()[:120]
        loop = build_return_loop(g.db, filters, date.today(), loop_view, focus)
        sla = build_step_sla_board(g.db, filters)

        def insight_href(level=''):
            args = request.args.to_dict()
            args.pop('sev', None)
            if level:
                args['sev'] = level
            return url_for('insights', **args)

        shown = [issue for issue in issues if issue['severity'] == sev] if sev else issues
        return render_template(
            'insights.html',
            title='จุดผิดปกติ',
            filters=filters,
            issues=shown,
            provinces=provinces,
            families=families,
            batches=batches,
            sev=sev,
            all_href=insight_href(),
            high_href=insight_href('high'),
            medium_href=insight_href('medium'),
            low_href=insight_href('low'),
            high_count=sum(issue['count'] for issue in issues if issue['severity'] == 'high'),
            medium_count=sum(issue['count'] for issue in issues if issue['severity'] == 'medium'),
            low_count=sum(issue['count'] for issue in issues if issue['severity'] == 'low'),
            board=loop,
            sla=sla,
            digest=morning_digest(g.db),
            mismatches=open_mismatches(g.db),
        )
    insights = (app.get('/insights'))(insights)
    def _report_bundle():
        filters = _apply_range(parse_filters(request.args))
        tickets = (filtered_tickets(g.db, filters)).all()
        rows, totals = build_report(tickets)
        subtitle = f"{(_span_label(filters))} · {(totals['count'])} เที่ยว · ส่ง {(qty_text(totals['sent']))} ถัง"
        return (filters, rows, totals, subtitle)
    def report():
        if ((g.user).role not in frozenset({'sc', 'admin', 'sale'})):
            return redirect(url_for('field_board'))
        filters = _apply_range(parse_filters(request.args))
        totals = report_summary(g.db, filters)
        subtitle = f"{(_span_label(filters))} · {(totals['count'])} เที่ยว · ส่ง {(qty_text(totals['sent']))} ถัง"
        provinces, families, batches = _options()
        export_href = url_for('report_export')
        if request.query_string:
            export_href = (export_href + ('?' + (request.query_string).decode()))
        if filters.get('bp'):
            return redirect(url_for('stock_detail', bp_code=filters['bp']))
        companies, cpage, cpages, ctotal, cstart_index = build_company_board(g.db, filters, page=page_arg('cpage'), per_page=20)
        cstart = (0 if (ctotal == 0) else (cstart_index + 1))
        cend = min((cstart_index + 20), ctotal)
        ordered = (filtered_tickets(g.db, filters)).order_by(Ticket.delivery_date, Ticket.ticket_no, Ticket.id)
        page, pages, total, tickets = paginate(ordered, per_page=40)
        rows, _page_totals = build_report(tickets)
        start, end = page_bounds(page, total, 40)
        return render_template('report.html', title='รายงาน', filters=filters, rows=rows, totals=totals, subtitle=subtitle, provinces=provinces, families=families, batches=batches, page=page, pages=pages, total=total, start=start, end=end, export_href=export_href, companies=companies, cpage=cpage, cpages=cpages, ctotal=ctotal, cstart=cstart, cend=cend)
    report = (app.get('/report'))(report)
    def report_export():
        if ((g.user).role not in frozenset({'sc', 'admin', 'sale'})):
            abort(403)
        filters, rows, totals, subtitle = _report_bundle()
        book = report_workbook(rows, totals, subtitle)
        buffer = BytesIO()
        book.save(buffer)
        buffer.seek(0)
        stamp = (date.today)().strftime('%Y%m%d')
        return send_file(buffer, as_attachment=True, download_name=f'drum-report-{(stamp)}.xlsx', mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    report_export = (app.get('/report/export'))(report_export)
    def flow():
        return redirect((url_for('guide') + '#trip'))
    flow = (app.get('/flow'))(flow)
    def tickets():
        if ((g.user).role not in frozenset({'sc', 'admin', 'sale'})):
            return redirect(url_for('field_board'))
        filters = parse_filters(request.args)
        lane_defs = (('sale', 'ฝ่ายขาย', (1, 2)), ('pay', 'คลังจ่าย', (3,)), ('drive', 'คนขับ', (4,)), ('customer', 'ลูกค้า', (5,)), ('back', 'คลังรับคืน', (6,)), ('done', 'ปิดแล้ว', (7, 8)))
        lane_steps = {key: steps for key, _label, steps in lane_defs}
        lane = ((request.args).get('lane') if ((request.args).get('lane') in lane_steps) else '')
        open_filters = dict(filters)
        open_filters['step'] = ''
        base = _scope_tickets(filtered_tickets(g.db, open_filters))
        by_step = dict((base.order_by(None)).with_entities(Ticket.step, (func.count)(Ticket.id)).group_by(Ticket.step).all())
        def lane_href(key=''):
            args = (request.args).to_dict()
            args.pop('lane', None)
            args.pop('step', None)
            args.pop('page', None)
            if key:
                args['lane'] = key
            return url_for('tickets', **args)
        chosen_step = (int(filters['step']) if filters['step'] else 0)
        active_lane = ('' if chosen_step else lane)
        lanes = []
        for key, label, steps in lane_defs:
            lanes.append({'key': key, 'label': label, 'count': sum((by_step.get(number, 0) for number in (steps))), 'href': lane_href(key), 'on': ((active_lane == key) or ((not active_lane) and ((chosen_step in steps) and (len(steps) == 1))))})
        query = base
        if chosen_step:
            query = query.filter((Ticket.step == chosen_step))
        else:
            if lane:
                query = query.filter((Ticket.step).in_(lane_steps[lane]))
        page, pages, total, rows = paginate(query)
        provinces, families, batches = _options()
        return render_template('tickets.html', title='เที่ยว', filters=filters, rows=rows, page=page, pages=pages, total=total, provinces=provinces, families=families, batches=batches, lanes=lanes, lane=lane, all_count=sum(by_step.values()), all_href=lane_href(), all_on=((not lane) and (not chosen_step)), next_act={1: 'ส่งต่อคลัง', 2: 'ส่งต่อคลัง', 3: 'คลังตรวจจำนวน', 4: 'คนขับบันทึกคืน', 5: 'ลูกค้าตรวจรับ', 6: 'คลังรับคืน', 7: 'แจ้งปิดงาน', 8: 'ปิดแล้ว'})
    tickets = (app.get('/tickets'))(tickets)
    def ticket_detail(ticket_id):
        ticket = (g.db).get(Ticket, ticket_id)
        if ticket:
            if (not can_see_ticket(g.user, ticket)):
                abort(404)
        else:
            abort(404)
        card = None
        if ticket.bp_code:
            card = ledger(g.db, ticket.bp_code, branch=branch_of(g.db, ticket.branch_id))
        brought = (_brought_forward(card, ticket) if card else None)
        viewer = ticket_viewer(g.user, ticket, ((request.args).get('as') or ''))
        own_section = (((g.user).role == 'admin') or (viewer == (VIEW_OF.get)((g.user).role)))
        spans = ticket_step_spans(ticket, limits=load_sla(g.db), band=route_band(ticket.province, load_route_bands(g.db)))
        mismatches = [row for row in open_mismatches(g.db, limit=20) if row.ticket_id == ticket.id]
        return render_template('ticket.html', title=ticket.ticket_no, ticket=ticket, card=card, brought=brought, viewer=viewer, own_section=own_section, can_photo=(can_attach_photo(g.user, ticket) and own_section), lock=latest_lock(g.db, ticket.bp_code), plant=plant_for(g.db, ticket.bp_code), branches=branches_for(g.db, ticket.bp_code), spans=spans, mismatches=mismatches, today=(datetime.now)().date())
    ticket_detail = (app.get('/tickets/<int:ticket_id>'))(ticket_detail)
    def ticket_sheet(ticket_id):
        ticket = (g.db).get(Ticket, ticket_id)
        if ticket:
            if (not can_see_ticket(g.user, ticket)):
                abort(404)
        else:
            abort(404)
        from services import drums_left
        card = (ledger(g.db, ticket.bp_code, branch=branch_of(g.db, ticket.branch_id)) if ticket.bp_code else None)
        brought = (_brought_forward(card, ticket) if card else None)
        left = drums_left(ticket)
        shots = []
        for photo in (ticket.photos or []):
            path = ((photo.rel_path) or '').lower()
            if path.endswith(('.jpg', '.jpeg', '.png', '.webp', '.mp4', '.webm', '.mov')):
                shots.append(photo)
        return render_template('ticket_sheet.html', title=f'ใบสรุป {ticket.ticket_no}', ticket=ticket, brought=brought, left=left, shots=shots)
    ticket_sheet = (app.get('/tickets/<int:ticket_id>/sheet'))(ticket_sheet)
    def ticket_action(ticket_id):
        check_csrf()
        ticket = (g.db).get(Ticket, ticket_id)
        if ticket:
            if (not can_see_ticket(g.user, ticket)):
                abort(404)
        else:
            abort(404)
        saved_id = ticket.id
        form = (request.form).to_dict(flat=True)
        if ((g.user).role != 'admin'):
            form['role'] = EVENT_ROLE[(g.user).role]
        if ((g.user).role == 'sale'):
            if ((form.get('action') or '') == 'correct'):
                form = {key: form[key] for key in ('action', 'role', 'actor_name', 'note', 'sent_qty', 'adjust_reason') if (key in form)}
        elif ((g.user).role == 'sc'):
            if ((form.get('action') or '') == 'correct'):
                keep = (set() | set(frozenset({'reject_empty_qty', 'reject_empty_note', 'reject_product_qty', 'reject_product_note', 'note', 'adjust_reason', 'plate', 'role', 'sent_qty', 'actor_name', 'action', 'returned_qty', 'do_number'})))
                form = {key: form[key] for key in keep if (key in form)}
        action_name = (form.get('action') or 'save').strip()
        denied = ticket_action_error(g.user, ticket, action_name)
        if denied:
            flash(denied, 'error')
            back_as = ((request.form).get('return_as') or '').strip()
            if back_as in {'sale', 'sc', 'ship', 'customer'}:
                return redirect(url_for('ticket_detail', ticket_id=saved_id, **{'as': back_as}))
            return redirect(url_for('ticket_detail', ticket_id=saved_id))
        before_step = ticket.step
        try:
            error = apply_ticket_action(g.db, ticket, form)
        except ValueError as exc:
            error = str(exc)
        if error:
            (g.db).rollback()
            flash(error, 'error')
        else:
            follow_ticket(g.db, ticket, before_step, action_name, g.user, ip=_client_ip())
            (g.db).commit()
            done = {'branch': 'แก้สาขาแล้ว คลังและขนส่งเห็นคำใหม่', 'recall': 'ดึงกลับมาที่ฝ่ายขายแล้ว', 'ack': 'รับทราบและปิดงานแล้ว', 'dispatch': 'บันทึกสถานะการส่งแล้ว', 'release': 'ส่งต่อคลังแล้ว', 'plan': 'บันทึกแผนแล้ว'}
            flash(done.get(action_name, 'บันทึกตั๋วแล้ว'), 'ok')
        back_as = ((request.form).get('return_as') or '').strip()
        if back_as in {'sale', 'sc', 'ship', 'customer'}:
            return redirect(url_for('ticket_detail', ticket_id=saved_id, **{'as': back_as}))
        return redirect(url_for('ticket_detail', ticket_id=saved_id))
    ticket_action = (app.post('/tickets/<int:ticket_id>'))(ticket_action)
    def mismatch_clear(mismatch_id):
        check_csrf()
        if (g.user).role not in {'admin', 'sale', 'sc', 'ship'}:
            abort(403)
        from models import ReadMismatch
        row = (g.db).get(ReadMismatch, mismatch_id)
        if not row:
            abort(404)
        ticket = (g.db).get(Ticket, row.ticket_id)
        if not ticket or not can_see_ticket(g.user, ticket):
            abort(404)
        row.cleared_at = datetime.now()
        _audit('mismatch-clear', ticket.ticket_no, f"ตรวจแล้ว {row.field_name}: {row.read_value} → {row.ticket_value}", entity='ticket', entity_id=ticket.id, href=f"/tickets/{ticket.id}")
        (g.db).commit()
        back = _safe_next((request.form).get('next')) or url_for('ticket_detail', ticket_id=ticket.id)
        flash('รับทราบรายการตรวจค่าแล้ว', 'ok')
        return redirect(back)
    mismatch_clear = (app.post('/mismatches/<int:mismatch_id>/clear'))(mismatch_clear)
    def _store_ticket_media(ticket):
        uploads = [item for item in request.files.getlist('photo') if item and item.filename]
        saved = []
        skipped = []
        heic_failed = False
        for upload in uploads[:12]:
            prepared, reason = prepare_upload(upload, MEDIA_FILE_LIMIT)
            if not prepared:
                skipped.append(upload.filename)
                if reason == 'heic':
                    heic_failed = True
                continue
            blob, ext = prepared
            save_photo(g.db, ticket, blob, upload.filename, ext)
            saved.append(upload.filename)
        if len(uploads) > 12:
            skipped.extend(item.filename for item in uploads[12:])
        return saved, skipped, heic_failed
    def _media_error(heic_failed):
        if heic_failed:
            return 'ไฟล์ HEIC จากไอโฟนใช้ไม่ได้ ให้เลือกภาพเป็น JPEG หรือถ่ายใหม่เป็น JPG'
        return 'ใช้ไฟล์ JPG, PNG, WEBP, MP4, WEBM หรือ MOV ที่เปิดได้จริง และไฟล์ละไม่เกิน 25 MB'
    def ticket_photo(ticket_id):
        check_csrf()
        ticket = (g.db).get(Ticket, ticket_id)
        if ticket:
            if (not can_see_ticket(g.user, ticket)):
                abort(404)
        else:
            abort(404)
        if (not can_attach_photo(g.user, ticket)):
            flash('แนบหลักฐานได้เฉพาะคิวของตัวเอง', 'error')
            return redirect(url_for('ticket_detail', ticket_id=ticket.id))
        back = (_safe_next((request.form).get('next')) or (url_for('ticket_detail', ticket_id=ticket.id) + '#evidence'))
        named = [item for item in request.files.getlist('photo') if item and item.filename]
        if not named:
            flash('เลือกไฟล์ก่อน', 'error')
            return redirect(back)
        saved, skipped, heic_failed = _store_ticket_media(ticket)
        if not saved:
            flash(_media_error(heic_failed), 'error')
            return redirect(back)
        note = 'แนบ ' + str(len(saved)) + ' ไฟล์: ' + ', '.join(saved)
        if skipped:
            note += ' · ข้าม ' + ', '.join(skipped)
        _audit('ticket-photo', ticket.ticket_no, note[:500], entity='ticket', entity_id=ticket.id, href=f"/tickets/{ticket.id}#evidence")
        g.db.commit()
        extra = ' · ไฟล์ HEIC แปลงไม่ได้' if heic_failed else ''
        flash(('แนบ ' + str(len(saved)) + ' ไฟล์แล้ว') + ((' ข้าม ' + str(len(skipped)) + ' ไฟล์') if skipped else '') + extra, 'ok')
        return redirect(back)
    ticket_photo = (app.post('/tickets/<int:ticket_id>/photo'))(ticket_photo)
    def ticket_photo_delete(ticket_id, photo_id):
        check_csrf()
        ticket = g.db.get(Ticket, ticket_id)
        photo = g.db.get(TicketPhoto, photo_id)
        if not ticket or not can_see_ticket(g.user, ticket):
            abort(404)
        if not photo or photo.ticket_id != ticket.id:
            abort(404)
        back = _safe_next(request.form.get('next')) or (url_for('ticket_detail', ticket_id=ticket.id) + '#evidence')
        if not can_attach_photo(g.user, ticket):
            flash('ลบไฟล์ได้เฉพาะคิวของตัวเอง', 'error')
            return redirect(back)
        name = photo.original_name or 'ไฟล์'
        delete_photo(photo)
        g.db.delete(photo)
        _audit('ticket-photo-remove', ticket.ticket_no, name[:180], entity='ticket', entity_id=ticket.id, href=f"/tickets/{ticket.id}#evidence")
        g.db.commit()
        flash('ลบไฟล์แล้ว', 'ok')
        return redirect(back)
    ticket_photo_delete = (app.post('/tickets/<int:ticket_id>/photo/<int:photo_id>/delete'))(ticket_photo_delete)
    def field_board():
        allowed = field_roles(g.user)
        if not allowed:
            abort(403)
        today = datetime.now().date()
        clock = datetime.now()
        ready = or_(Ticket.dispatch.is_(None), Ticket.dispatch == "", Ticket.dispatch == "send")
        seek = (request.args.get("q") or "").strip()
        province = (request.args.get("province") or "").strip()
        queue = request.args.get("queue") or "wait"
        if queue not in {"sent", "wait", "held", "ack", "all"}:
            queue = "wait"
        when = request.args.get("when") or ""
        if when not in {"due", "today", "overdue", "later"}:
            when = ""
        filters = None
        provinces = []
        families = []
        batches = []
        sale_counts = {"wait": 0, "held": 0, "sent": 0, "ack": 0, "all": 0}
        if "sale" in allowed:
            filters = parse_filters(request.args, batch="all", drum="recirc")
            filters["step"] = ""
            sale_base = _scope_tickets(filtered_tickets(g.db, filters))
            sale_counts["wait"] = sale_base.filter(Ticket.step <= 2, ready).count()
            sale_counts["held"] = sale_base.filter(Ticket.step <= 2, ~ready).count()
            sale_counts["sent"] = sale_base.filter(Ticket.step >= 3, Ticket.step <= 6).count()
            sale_counts["ack"] = sale_base.filter(Ticket.step == 7).count()
            sale_counts["all"] = sale_base.filter(Ticket.step <= 7).count()
            provinces, families, batches = _options()

        def yard_base(lane_id, steps, with_province=True):
            return _text_query(_lane_query(lane_id, steps), seek, province if with_province else "")

        lanes = []
        open_lanes = set()
        for lane_id, label, steps, help_text in LANES:
            if lane_id not in allowed:
                continue
            open_lanes.add(lane_id)
            buckets = {"today": 0, "overdue": 0, "later": 0, "due": 0}
            if lane_id != "sale":
                buckets = _when_counts(yard_base(lane_id, steps), today)
            due = (sale_counts["wait"] + sale_counts["ack"]) if lane_id == "sale" else buckets["due"]
            lanes.append({
                "id": lane_id,
                "label": label,
                "help": help_text,
                "steps": steps,
                "buckets": buckets,
                "due": due,
                "count": due,
            })
        role = request.args.get("role") or ""
        if role not in open_lanes:
            if g.user.role == "sale" and "sale" in open_lanes:
                role = "sale"
            else:
                pool = [lane for lane in lanes if lane["id"] != "done"] or lanes
                role = max(pool, key=lambda lane: lane["due"])["id"]
        if not when:
            when = "today" if role == "done" else "due"
        if role == "done" and when == "due":
            when = "today"
        for lane in lanes:
            if lane["id"] == "sale":
                lane["count"] = sale_counts[queue] if role == "sale" else sale_counts["wait"] + sale_counts["ack"]
            else:
                lane["count"] = lane["buckets"]["today" if lane["id"] == "done" and when == "due" else when]
        page = pages = total = None
        rows = []
        yard_provinces = []
        if role == "sale":
            sale_base = _scope_tickets(filtered_tickets(g.db, filters))
            if queue == "wait":
                listed = sale_base.filter(Ticket.step <= 2, ready)
            elif queue == "held":
                listed = sale_base.filter(Ticket.step <= 2, ~ready)
            elif queue == "sent":
                listed = sale_base.filter(Ticket.step >= 3, Ticket.step <= 6)
            elif queue == "ack":
                listed = sale_base.filter(Ticket.step == 7)
            else:
                listed = sale_base.filter(Ticket.step <= 7)
            page, pages, total, rows = paginate(listed.options(selectinload(Ticket.events)))
        else:
            steps = LANE_BY_ID[role][2]
            base = yard_base(role, steps)
            yard_provinces = [
                name for (name,) in yard_base(role, steps, with_province=False).with_entities(Ticket.province).distinct().order_by(Ticket.province).all()
                if name
            ]
            if province and province not in yard_provinces:
                yard_provinces.append(province)
                yard_provinces.sort()
            page, pages, total, rows = paginate(_when_query(base, when, today).options(selectinload(Ticket.events)).order_by(Ticket.delivery_date, Ticket.customer_name, Ticket.id))
        limits = load_sla(g.db)
        bands = load_route_bands(g.db)
        for row in rows:
            row.field_marks = field_card_marks(row, limits, bands, today, clock)
        active = LANE_BY_ID[role]
        if role == "sale":
            lane_help = "รอส่งต่อคือเที่ยวที่พร้อมให้คลัง ระงับหรือไม่ส่งวันนี้แยกไว้ต่างหาก"
        elif role == "done":
            lane_help = active[3]
        elif when == "today":
            lane_help = f"งานที่ถึงคิวนี้ในวันนี้ · {active[3]}"
        elif when == "overdue":
            lane_help = f"วันส่งผ่านมาแล้วและยังอยู่คิวนี้ · {active[3]}"
        elif when == "later":
            lane_help = f"วันส่งยังมาไม่ถึง · {active[3]}"
        else:
            lane_help = f"วันนี้และที่ค้างจากวันก่อน · {active[3]}"
        return render_template(
            "field.html",
            title="หน้างาน",
            role=role,
            rows=rows,
            lanes=lanes,
            lane_help=lane_help,
            today=today,
            when=when,
            needs_bp=(g.user.role == "customer" and not g.user.bp_code),
            filters=filters,
            provinces=provinces,
            families=families,
            batches=batches,
            yard_provinces=yard_provinces,
            page=page,
            pages=pages,
            total=total,
            queue=queue,
            wait_count=sale_counts["wait"],
            held_count=sale_counts["held"],
            sent_count=sale_counts["sent"],
            ack_count=sale_counts["ack"],
            all_count=sale_counts["all"],
            buckets=next(lane["buckets"] for lane in lanes if lane["id"] == role),
            show_run=(g.user.role in {"ship", "sc", "admin", "sale"}),
            seek=seek,
        )
    field_board = (app.get('/field'))(field_board)
    def field_release():
        check_csrf()
        if ((g.user).role not in frozenset({'admin', 'sale'})):
            abort(403)
        released = 0
        skipped = 0
        for raw in (request.form).getlist('ticket_id'):
            if (not (str(raw)).isdigit()):
                skipped = (skipped + 1)
                continue
            ticket = (g.db).get(Ticket, int(raw))
            if ticket:
                if (not (ticket.step > 2)):
                    if (ticket.dispatch not in (None, '', 'send')):
                        skipped = (skipped + 1)
                        continue
                else:
                    skipped = (skipped + 1)
                    continue
            else:
                skipped = (skipped + 1)
                continue
            before_step = ticket.step
            error = apply_ticket_action(g.db, ticket, {'action': 'release', 'actor_name': (g.user).display_name, 'dispatch': 'send', 'role': 'ฝ่ายขาย', 'admin_note': (ticket.admin_note or '')})
            if error:
                skipped = (skipped + 1)
                continue
            follow_ticket(g.db, ticket, before_step, 'release', g.user, ip=_client_ip())
            released = (released + 1)
        if released:
            (g.db).commit()
            flash((f'ส่งต่อคลัง {(released)} เที่ยว' + (f' ข้าม {(skipped)} เที่ยว' if skipped else '')), 'ok')
        else:
            (g.db).rollback()
            flash('ยังไม่มีเที่ยวที่ส่งต่อได้', 'error')
        return redirect(url_for('field_board', role='sale', queue='wait'))
    field_release = (app.post('/field/release'))(field_release)
    def field_run():
        if ((g.user).role not in frozenset({'ship', 'sc', 'admin', 'sale'})):
            abort(403)
        raw_day = ((request.args).get('date') or '')
        try:
            day = ((datetime.strptime)(raw_day, '%Y-%m-%d').date() if raw_day else (datetime.now)().date())
        except ValueError:
            day = (datetime.now)().date()
        tickets = (_scope_tickets((g.db).query(Ticket))).filter((Ticket.dispatch == 'send'), (Ticket.delivery_date == day), (Ticket.step >= 3), (Ticket.step < 8)).order_by(Ticket.province, Ticket.plate, Ticket.customer_name, Ticket.id).all()
        groups = []
        for ticket in tickets:
            province = (ticket.province or 'ไม่ระบุจังหวัด')
            if groups:
                if ((groups[-1])['province'] != province):
                    groups.append({'province': province, 'trips': []})
            else:
                groups.append({'province': province, 'trips': []})
            (groups[-1])['trips'].append(ticket)
        return render_template('field_run.html', title='ใบวิ่ง', day=day, groups=groups, total=len(tickets))
    field_run = (app.get('/field/run'))(field_run)
    def field_job(ticket_id):
        ticket = (g.db).get(Ticket, ticket_id)
        if ticket:
            if (not can_see_ticket(g.user, ticket)):
                abort(404)
        else:
            abort(404)
        allowed = field_roles(g.user)
        if (not allowed):
            abort(403)
        role = ((request.args).get('role') or _field_role_for_step(ticket.step))
        if (not (role not in YARD_ROLES)):
            if (role not in allowed):
                return redirect(url_for('ticket_detail', ticket_id=ticket.id))
        else:
            return redirect(url_for('ticket_detail', ticket_id=ticket.id))
        card = (ledger(g.db, ticket.bp_code, branch=branch_of(g.db, ticket.branch_id)) if ticket.bp_code else None)
        brought = (_brought_forward(card, ticket) if card else None)
        if (role in frozenset({'driver', 'customer'})):
            return render_template('field_job.html', title=(ticket.customer_name or 'นับถัง'), ticket=ticket, role=role, brought=brought, can_act=((ticket.dispatch == 'send') and (ticket.step == {'out': 3, 'driver': 4, 'customer': 5, 'in': 6}[role])), lock=latest_lock(g.db, ticket.bp_code), visit_url=url_for('visit', token=(_visit_serializer()).dumps({'ticket': ticket.id, 'role': role}), _external=True), plant=plant_for(g.db, ticket.bp_code))
        return render_template('field_job.html', title=(ticket.customer_name or 'นับถัง'), ticket=ticket, role=role, brought=brought, can_act=((ticket.dispatch == 'send') and (ticket.step == {'out': 3, 'driver': 4, 'customer': 5, 'in': 6}[role])), lock=latest_lock(g.db, ticket.bp_code), visit_url=None, plant=plant_for(g.db, ticket.bp_code))
    field_job = (app.get('/field/<int:ticket_id>'))(field_job)
    def field_job_post(ticket_id):
        check_csrf()
        ticket = (g.db).get(Ticket, ticket_id)
        if ticket:
            if (not can_see_ticket(g.user, ticket)):
                abort(404)
        else:
            abort(404)
        role = ((request.form).get('field_role') or '')
        if (not (role not in YARD_ROLES)):
            if (role not in field_roles(g.user)):
                abort(403)
        else:
            abort(403)
        saved_id = ticket.id
        before_step = ticket.step
        action_name = ((request.form).get('action') or 'save').strip()
        try:
            error = apply_field_action(g.db, ticket, request.form)
        except ValueError as exc:
            error = str(exc)
        if error:
            (g.db).rollback()
            flash(error, 'error')
            return redirect(url_for('field_job', ticket_id=saved_id, role=role))
        follow_ticket(g.db, ticket, before_step, action_name, g.user, ip=_client_ip())
        (g.db).commit()
        flash(('ส่งกลับแล้ว' if (((request.form).get('action') or '') == 'reject') else 'บันทึกจำนวนแล้ว'), 'ok')
        return redirect(url_for('field_board', role=role))
    field_job_post = (app.post('/field/<int:ticket_id>'))(field_job_post)
    def stock():
        if ((g.user).role == 'ship'):
            return redirect(url_for('field_board'))
        if ((g.user).role == 'customer'):
            if (not (g.user).bp_code):
                flash('บัญชียังไม่ผูกกับรหัสลูกค้า', 'error')
                return redirect(url_for('field_board'))
            return redirect(url_for('stock_detail', bp_code=(g.user).bp_code))
        board = customer_board(g.db, q=((request.args).get('q') or ''), province=((request.args).get('prov') or ''), state=((request.args).get('state') if ((request.args).get('state') in frozenset({'ready', 'open', 'nocount', 'wait'})) else ''), sort=((request.args).get('sort') if ((request.args).get('sort') in frozenset({'name', 'trips', 'sent', 'wait', 'balance', 'age'})) else 'sent'), page=page_arg())
        return render_template('stock.html', title='การ์ดถัง', board=board, rows=board['rows'])
    stock = (app.get('/stock'))(stock)
    def stock_detail(bp_code):
        if ((g.user).role == 'ship'):
            return redirect(url_for('field_board'))
        if ((g.user).role == 'customer') and ((g.user).bp_code != bp_code):
            abort(403)
        branches = branches_for(g.db, bp_code)
        chosen = None
        raw_branch = ((request.args).get('branch') or '').strip()
        if raw_branch.isdigit():
            chosen = next((row for row in branches if row.id == int(raw_branch)), None)
        card = ledger(g.db, bp_code, branch=chosen)
        if (not card['tickets']):
            if (not card['opening']):
                if (chosen is None):
                    abort(404)
        counted = list(card['tickets'])
        history = slice_rows(card['rows'], page_arg('hpage'), 30)
        card['history_total'] = history['total']
        card['rows'] = history['rows']
        card['history_page'] = history
        return render_template('stock_detail.html', title='การ์ดถัง', card=card, counted=counted, included=[], counted_on=(date.today)(), can_open=can_count_opening(g.user), lock=latest_lock(g.db, bp_code), blanks=[trip for trip in counted if (trip.returned_qty is None)], branches=branches)
    stock_detail = (app.get('/stock/<bp_code>'))(stock_detail)
    def stock_branch(bp_code):
        check_csrf()
        if ((g.user).role in frozenset({'ship', 'customer'})):
            abort(403)
        name = ((request.form).get('name') or '').strip()
        branch = ensure_branch(g.db, bp_code, name, (g.user).display_name if g.user else None)
        if (branch is None):
            flash('ระบุชื่อสาขา', 'error')
            return redirect(url_for('stock_detail', bp_code=bp_code))
        (g.db).commit()
        return redirect(url_for('stock_detail', bp_code=bp_code, branch=branch.id))
    stock_branch = (app.post('/stock/<bp_code>/branch'))(stock_branch)

    def stock_aging():
        if (g.user).role not in {'admin', 'sale', 'sc'}:
            abort(403)
        board = aging_board(g.db)
        return render_template('stock_aging.html', title='อายุถังค้าง', board=board)
    stock_aging = (app.get('/aging'))(stock_aging)

    def sla_settings():
        _allow('admin')
        if request.method == 'POST':
            check_csrf()
            error = save_time_rules(g.db, request.form)
            if error:
                g.db.rollback()
                flash(error, 'error')
            else:
                g.db.commit()
                flash('บันทึกเกณฑ์เวลาแล้ว', 'ok')
            return redirect(url_for('sla_settings'))
        rules = time_rule_view(g.db)
        g.db.commit()
        return render_template('sla_settings.html', title='เกณฑ์เวลา', rules=rules)
    sla_settings = (app.route('/settings/time', methods=['GET', 'POST']))(sla_settings)
    def stock_opening(bp_code):
        check_csrf()
        if (not can_count_opening(g.user)):
            abort(403)
        card = ledger(g.db, bp_code)
        if (not card['tickets']):
            if (not card['opening']):
                abort(404)
        try:
            qty = _decimal_form('qty')
            as_of = (datetime.strptime)(((request.form).get('as_of') or ''), '%Y-%m-%d').date()
        except ValueError:
            flash('ใส่วันที่และจำนวนที่นับได้', 'error')
            return redirect(url_for('stock_detail', bp_code=bp_code))
        if (qty is not None):
            if (qty < 0):
                flash('ยอดยกมาต้องไม่เว้นว่างและไม่ติดลบ', 'error')
                return redirect(url_for('stock_detail', bp_code=bp_code))
        else:
            flash('ยอดยกมาต้องไม่เว้นว่างและไม่ติดลบ', 'error')
            return redirect(url_for('stock_detail', bp_code=bp_code))
        name = ((request.form).get('created_by') or '').strip()
        if (not name):
            flash('กรอกชื่อผู้บันทึก', 'error')
            return redirect(url_for('stock_detail', bp_code=bp_code))
        note = ((request.form).get('note') or '').strip()
        lock = latest_lock(g.db, bp_code)
        if lock:
            if (as_of <= lock.through_date):
                if (len(note) < 4):
                    flash(f'ปิดงวดถึง {(thai_day(lock.through_date))} แล้ว การนับในช่วงนั้นต้องกรอกเหตุผลในช่องหมายเหตุ', 'error')
                    return redirect(url_for('stock_detail', bp_code=bp_code))
        row = save_opening(g.db, bp_code, as_of, qty, (note or None), name, card['name'])
        gap = ('ยังเทียบไม่ได้' if (row.variance is None) else qty_text(row.variance))
        _audit('opening', bp_code, f"นับได้ {(qty_text(qty))} · ส่วนต่าง {gap}", entity='opening', entity_id=bp_code, href=f"/stock/{bp_code}")
        if (row.variance not in (None, 0)):
            people = (g.db).query(User).filter(User.active.is_(True), User.role.in_(('sale', 'sc'))).all()
            notify_users(g.db, people, 'ยอดยกมาไม่ตรงการ์ด', f"{(card['name'] or bp_code)} · ส่วนต่าง {(qty_text(row.variance))}", f"/stock/{bp_code}", kind='stock', skip_id=((g.user).id if g.user else None))
        (g.db).commit()
        if (row.variance is None):
            flash('บันทึกยอดยกมาแล้ว ยังไม่มีการ์ดเดิมให้เทียบ', 'ok')
        else:
            if (row.variance == 0):
                flash('บันทึกยอดยกมาแล้ว ตรงกับการ์ด', 'ok')
            else:
                flash(f'บันทึกยอดยกมาแล้ว ส่วนต่างจากการ์ด {(qty_text(row.variance))} ใบ', 'ok')
        return redirect(url_for('stock_detail', bp_code=bp_code))
    stock_opening = (app.post('/stock/<bp_code>/opening'))(stock_opening)
    def stock_lock(bp_code):
        check_csrf()
        if (not can_count_opening(g.user)):
            abort(403)
        card = ledger(g.db, bp_code)
        if (not card['tickets']):
            if (not card['opening']):
                abort(404)
        try:
            through = (datetime.strptime)(((request.form).get('through') or ''), '%Y-%m-%d').date()
        except ValueError:
            flash('ใส่วันที่ปิดงวด', 'error')
            return redirect(url_for('stock_detail', bp_code=bp_code))
        locked_by = ((request.form).get('locked_by') or '').strip()
        note = ((request.form).get('note') or '')
        from services import period_checklist
        issues = period_checklist(g.db, bp_code, through)
        pending = ((issues['open_count'] and ((request.form).get('ack_open') != 'yes')) or ((issues['blank_count'] and ((request.form).get('ack_blank') != 'yes')) or (issues['negative'] and ((request.form).get('ack_minus') != 'yes'))))
        if pending:
            return render_template('stock_lock.html', title='ตรวจก่อนปิดงวด', card=card, through=through, locked_by=locked_by, note=note, issues=issues, bp_code=bp_code)
        try:
            close_period(g.db, bp_code, through, locked_by, note, user_id=((g.user).id if g.user else None), ip=_client_ip())
            (g.db).commit()
        except ValueError as exc:
            (g.db).rollback()
            flash((str(exc) or 'ปิดงวดไม่ได้'), 'error')
            return redirect(url_for('stock_detail', bp_code=bp_code))
        flash('ปิดงวดแล้ว การแก้เที่ยวในช่วงนี้ต้องกรอกเหตุผลการปรับปรุง', 'ok')
        return redirect(url_for('stock_detail', bp_code=bp_code))
    stock_lock = (app.post('/stock/<bp_code>/lock'))(stock_lock)
    def stock_statement(bp_code):
        if ((g.user).role in frozenset({'ship', 'customer'})):
            return redirect(url_for('field_board'))
        branches = branches_for(g.db, bp_code)
        chosen = None
        raw_branch = ((request.args).get('branch') or '').strip()
        if raw_branch.isdigit():
            chosen = next((row for row in branches if row.id == int(raw_branch)), None)
        card = ledger(g.db, bp_code, branch=chosen)
        if (not card['tickets']):
            if (not card['opening']):
                if (chosen is None):
                    abort(404)
        def _parse_day(name):
            raw = ((request.args).get(name) or '').strip()
            if (not raw):
                return None
            return (datetime.strptime)(raw, '%Y-%m-%d').date()
        try:
            date_from = _parse_day('date_from')
            date_to = _parse_day('date_to')
        except ValueError:
            flash('วันที่ในใบแจ้งยอดไม่ถูกต้อง', 'error')
            return redirect(url_for('stock_detail', bp_code=bp_code, branch=(chosen.id if chosen else None)))
        statement = build_statement(g.db, bp_code, date_from, date_to, branch=chosen)
        return render_template('statement.html', title='ใบแจ้งยอด', statement=statement, bp_code=bp_code, branches=branches, branch=chosen)
    stock_statement = (app.get('/stock/<bp_code>/statement'))(stock_statement)
    def search():
        if ((g.user).role in frozenset({'ship', 'customer'})):
            return redirect(url_for('field_board'))
        from models import CustomerBranch, OpeningBalance
        from services import drums_left, ledger, opening_map
        q = ((request.args).get('q') or '').strip()[:80]
        trips = []
        customers = []
        if (len(q) >= 2):
            like = f'%{(q)}%'
            trips = (_scope_tickets((g.db).query(Ticket))).filter(or_((Ticket.customer_name).like(like), (Ticket.bp_code).like(like), (Ticket.ticket_no).like(like), (Ticket.order_raw).like(like), (Ticket.order_doc).like(like), (Ticket.customer_po).like(like), (Ticket.plate).like(like), (Ticket.admin_note).like(like), (Ticket.item_name).like(like), (Ticket.do_number).like(like), (Ticket.province).like(like))).order_by((Ticket.delivery_date).desc(), (Ticket.id).desc()).limit(30).all()
            seen = set()
            openings = opening_map(g.db)
            def add_customer(bp_code, fallback_name='', branch=None):
                key = (bp_code, (branch.id if branch else None))
                if ((not bp_code) or (key in seen) or ((g.user).role == 'customer')):
                    return None
                seen.add(key)
                card = ledger(g.db, bp_code, openings, branch=branch)
                customers.append({'bp': bp_code, 'name': (card.get('name') or fallback_name or bp_code), 'branch_id': (branch.id if branch else None), 'branch_name': (branch.name if branch else ''), 'province': (card.get('province') or ''), 'balance': card.get('balance'), 'blocked': card.get('blocked'), 'trips': len(card.get('tickets') or [])})
            for branch in (g.db).query(CustomerBranch).filter(or_((CustomerBranch.name).like(like), (CustomerBranch.bp_code).like(like))).order_by(CustomerBranch.id).limit(8).all():
                add_customer(branch.bp_code, branch=branch)
                if (len(customers) >= 10):
                    break
            for trip in trips:
                if (len(customers) >= 10):
                    break
                if (trip.bp_code and ((trip.bp_code, None) not in seen)):
                    add_customer(trip.bp_code, (trip.customer_name or trip.bp_code))
            if (len(customers) < 10):
                for row in (g.db).query(OpeningBalance.bp_code, func.max(OpeningBalance.customer_name)).filter(or_((OpeningBalance.customer_name).like(like), (OpeningBalance.bp_code).like(like))).group_by(OpeningBalance.bp_code).limit(8).all():
                    add_customer(row[0], (row[1] or row[0]))
                    if (len(customers) >= 10):
                        break
        return render_template('search.html', title='ค้นหา', q=q, trips=trips, customers=customers, drums_left=drums_left)
    search = (app.get('/search'))(search)
    def outside():
        _allow('admin', 'sale')
        from models import DeliveryLine
        from services import OUTSIDE_REASONS
        from services import outside_lines_query
        from services import outside_reason
        why = ((request.args).get('why') or '')
        if (why not in {key for key, _label in OUTSIDE_REASONS}):
            why = ''
        batch_id = ((request.args).get('batch') or '')
        if (batch_id != ''):
            if (not (str(batch_id)).isdigit()):
                batch_id = ''
        query = outside_lines_query(g.db, batch_id, why)
        page, pages, total, rows = paginate(query)
        batch_ids = [row[0] for row in (outside_lines_query(g.db)).order_by(None).with_entities(DeliveryLine.batch_id).distinct() if row[0]]
        rounds = ((g.db).query(UploadBatch).filter((UploadBatch.id).in_(batch_ids)).order_by((UploadBatch.id).desc()).all() if batch_ids else [])
        return render_template('outside.html', title='ไฟล์แผน', file_tab='outside', rows=rows, reasons={key: label for key, label in OUTSIDE_REASONS}, reason_of=outside_reason, rounds=rounds, why=why, batch_id=str(batch_id), page=page, pages=pages, total=total)
    outside = (app.get('/outside'))(outside)
    def outside_promote(line_id):
        _allow('admin', 'sale')
        check_csrf()
        from models import DeliveryLine
        from services import promote_outside_line
        from services import write_audit
        line = (g.db).get(DeliveryLine, line_id)
        back = url_for('outside', batch=((request.form).get('batch') or None), why=((request.form).get('why') or None), page=((request.form).get('page') or None))
        if (line is None):
            flash('ไม่พบแถวนี้ในไฟล์แผน', 'error')
            return redirect(back)
        try:
            ticket, created = promote_outside_line(g.db, line, ((g.user).display_name if g.user else ''), ((g.user).role if g.user else ''))
            _audit('admit-line', f"#{(line.batch_id)} แถว {((line.excel_row or ''))}", ticket.ticket_no, entity='ticket', entity_id=ticket.id, href=f"/tickets/{(ticket.id)}")
            (g.db).commit()
        except ValueError as exc:
            (g.db).rollback()
            flash((str(exc) or 'ให้นับถังไม่ได้'), 'error')
            return redirect(back)
        if created:
            flash(f'ให้นับถังแล้ว ออกตั๋ว {(ticket.ticket_no)}', 'ok')
        else:
            flash(f'ให้นับถังแล้ว ไปอยู่ตั๋ว {(ticket.ticket_no)}', 'ok')
        return redirect(back)
    outside_promote = (app.post('/outside/<int:line_id>/promote'))(outside_promote)
    def _load_visit(token):
        try:
            data = (_visit_serializer()).loads(token, max_age=604800)
        except (BadSignature, SignatureExpired):
            return None, '', True
        if not isinstance(data, dict):
            return None, '', False
        try:
            ticket_id = int(data.get('ticket') or 0)
        except (TypeError, ValueError):
            return None, '', False
        ticket = (g.db).get(Ticket, ticket_id)
        role = (data.get('role') or '')
        if (not ticket) or (role not in frozenset({'driver', 'customer'})):
            return None, '', False
        return ticket, role, False
    def _visit_live(ticket, role):
        return (ticket.dispatch == 'send') and (ticket.step == {'driver': 4, 'customer': 5}[role])
    def _store_visit_photos(ticket):
        return _store_ticket_media(ticket)
    def visit(token):
        ticket, role, expired = _load_visit(token)
        if expired:
            return render_template('visit.html', title='ลิงก์คิว', ticket=None, role='', can_act=False, token=token, dead=True)
        if not ticket:
            abort(404)
        if (request.method == 'POST'):
            check_csrf()
            form = (request.form).to_dict(flat=True)
            form['field_role'] = role
            before_step = ticket.step
            action_name = (form.get('action') or 'save').strip()
            try:
                error = apply_field_action(g.db, ticket, form)
            except ValueError as exc:
                error = str(exc)
            if error:
                (g.db).rollback()
                flash(error, 'error')
            else:
                visit_actor = (form.get('actor_name') or '').strip()
                follow_ticket(g.db, ticket, before_step, action_name, getattr(g, 'user', None), ip=_client_ip(), actor_name=visit_actor, actor_role=role)
                (g.db).commit()
                flash(('ส่งกลับแล้ว' if (action_name == 'reject') else 'บันทึกจำนวนแล้ว'), 'ok')
            return redirect(url_for('visit', token=token))
        can_act = _visit_live(ticket, role)
        return render_template('visit.html', title=ticket.ticket_no, ticket=ticket, role=role, can_act=can_act, token=token, dead=False, lock=latest_lock(g.db, ticket.bp_code))
    visit = (app.route('/visit/<token>', methods=['GET', 'POST']))(visit)
    def visit_photo(token):
        check_csrf()
        ticket, role, expired = _load_visit(token)
        back = url_for('visit', token=token) + '#evidence'
        if expired or (not ticket):
            abort(404)
        if not _visit_live(ticket, role):
            flash('แนบไฟล์ได้เฉพาะคิวที่กำลังกรอก', 'error')
            return redirect(back)
        named = [item for item in request.files.getlist('photo') if item and item.filename]
        if not named:
            flash('เลือกไฟล์ก่อน', 'error')
            return redirect(back)
        saved, skipped, heic_failed = _store_visit_photos(ticket)
        if not saved:
            flash(_media_error(heic_failed), 'error')
            return redirect(back)
        note = 'แนบ ' + str(len(saved)) + ' ไฟล์จากลิงก์คิว: ' + ', '.join(saved)
        if skipped:
            note += ' · ข้าม ' + ', '.join(skipped)
        _audit('ticket-photo', ticket.ticket_no, note[:500], entity='ticket', entity_id=ticket.id, href=f"/tickets/{ticket.id}#evidence")
        g.db.commit()
        extra = ' · ไฟล์ HEIC แปลงไม่ได้' if heic_failed else ''
        flash(('แนบ ' + str(len(saved)) + ' ไฟล์แล้ว') + ((' ข้าม ' + str(len(skipped)) + ' ไฟล์') if skipped else '') + extra, 'ok')
        return redirect(back)
    visit_photo = (app.post('/visit/<token>/photo'))(visit_photo)
    def visit_photo_delete(token, photo_id):
        check_csrf()
        ticket, role, expired = _load_visit(token)
        back = url_for('visit', token=token) + '#evidence'
        photo = g.db.get(TicketPhoto, photo_id)
        if expired or (not ticket) or (not photo) or (photo.ticket_id != ticket.id):
            abort(404)
        if not _visit_live(ticket, role):
            flash('ลบไฟล์ได้เฉพาะคิวที่กำลังกรอก', 'error')
            return redirect(back)
        name = photo.original_name or 'ไฟล์'
        delete_photo(photo)
        g.db.delete(photo)
        _audit('ticket-photo-remove', ticket.ticket_no, name[:180], entity='ticket', entity_id=ticket.id, href=f"/tickets/{ticket.id}#evidence")
        g.db.commit()
        flash('ลบไฟล์แล้ว', 'ok')
        return redirect(back)
    visit_photo_delete = (app.post('/visit/<token>/photo/<int:photo_id>/delete'))(visit_photo_delete)
    def data_table():
        _allow('admin', 'sale')
        filters = parse_filters(request.args, batch='latest', drum='all')
        query = line_query(g.db, filters)
        page, pages, total, rows = paginate(query)
        history = _upload_history(g.db)
        active = _active_upload(history, filters['batch'])
        from models import DeliveryLine
        provinces = [row[0] for row in (g.db).query(DeliveryLine.province).distinct().order_by(DeliveryLine.province).all() if row[0]]
        drum_qty = sum(((row.qty or 0) for row in (rows) if row.is_recirc))
        from models import AuditLog
        apage, apages, atotal, audits = paginate((g.db).query(AuditLog).order_by((AuditLog.id).desc()), key='apage')
        return render_template('data.html', title='ไฟล์แผน', filters=filters, rows=rows, page=page, pages=pages, total=total, history=history, active=active, audits=audits, apage=apage, apages=apages, atotal=atotal, provinces=provinces, drum_qty=drum_qty, file_tab='rows')
    data_table = (app.get('/data'))(data_table)
    def data_edit(batch_id):
        _allow('admin', 'sale')
        batch = (g.db).get(UploadBatch, batch_id)
        if (not batch):
            abort(404)
        if (request.method == 'POST'):
            check_csrf()
            upload = (request.files).get('file')
            file_bytes = None
            if upload:
                if upload.filename:
                    if (not (upload.filename).lower().endswith('.xlsx')):
                        flash('ใช้ไฟล์ .xlsx จาก ERP', 'error')
                        return redirect(url_for('data_edit', batch_id=batch.id))
                    file_bytes = upload.read()
                    if (not file_bytes):
                        flash('ไฟล์ว่าง', 'error')
                        return redirect(url_for('data_edit', batch_id=batch.id))
                    if len(file_bytes) > EXCEL_LIMIT:
                        flash('ไฟล์ใหญ่เกิน 40 MB', 'error')
                        return redirect(url_for('data_edit', batch_id=batch.id))
                    if not _is_xlsx_bytes(file_bytes):
                        flash('ไฟล์นี้ไม่ใช่ Excel .xlsx', 'error')
                        return redirect(url_for('data_edit', batch_id=batch.id))
            try:
                actor = ((g.user).display_name if g.user else None)
                stats = revise_batch(g.db, batch, ((request.form).get('original_name') or ''), ((request.form).get('note') or ''), file_bytes=file_bytes, actor=actor)
                _audit(('replace-file' if file_bytes else 'rename-file'), f"#{(batch.id)} {(batch.original_name)}", ('แทนที่ไฟล์ในรอบเดิม' if file_bytes else 'แก้ชื่อหรือหมายเหตุ'), entity='batch', entity_id=batch.id, href=f"/data?batch={(batch.id)}")
                (g.db).commit()
            except Exception as exc:
                (g.db).rollback()
                flash(f'แก้ไฟล์ไม่ได้: {(exc)}', 'error')
                return redirect(url_for('data_edit', batch_id=batch_id))
            if stats['replaced']:
                flash('แก้รอบ #{0} แล้ว · เที่ยวใหม่ {1} · อัปเดต {2} · ลบเที่ยวที่ยังไม่เริ่ม {3} · คงเที่ยวที่ทำแล้ว {4}'.format(batch.id, stats['created'], stats['refreshed'], stats['removed'], stats['kept']), 'ok')
            else:
                flash(f'บันทึกชื่อและหมายเหตุของรอบ #{(batch.id)} แล้ว', 'ok')
            return redirect((url_for('data_table', batch=batch.id) + '#rows'))
        return render_template('data_edit.html', title=f'แก้ไฟล์รอบ #{(batch.id)}', batch=batch, file_ok=(STORAGE / (batch.stored_name or '')).is_file(), ticket_count=(g.db).query(Ticket).filter((Ticket.batch_id == batch.id)).count())
    data_edit = (app.route('/data/<int:batch_id>/edit', methods=['GET', 'POST']))(data_edit)
    def data_delete(batch_id):
        _allow('admin', 'sale')
        check_csrf()
        batch = (g.db).get(UploadBatch, batch_id)
        if (not batch):
            abort(404)
        if (not _purge_ok(batch)):
            flash('ยืนยันไม่ครบ ยังไม่ลบรอบนี้', 'error')
            if ((request.form).get('back') == 'edit'):
                return redirect(url_for('data_edit', batch_id=batch.id))
            return redirect(url_for('data_table'))
        name = batch.original_name
        number = batch.id
        removed = delete_batch(g.db, batch)
        _audit('delete-batch', f"#{(number)} {(name)}", f"ลบเที่ยว {(removed)} เที่ยว", entity='batch', entity_id=number, href='/data')
        (g.db).commit()
        flash(f'ลบรอบ #{(number)} {(name)} แล้ว พร้อมเที่ยว {(removed)} เที่ยว แดชบอร์ดและสต็อกไม่เหลือข้อมูลของรอบนี้', 'ok')
        return redirect(url_for('data_table'))
    data_delete = (app.post('/data/<int:batch_id>/delete'))(data_delete)
    def excel_sheet():
        _allow('admin', 'sale')
        batches = (g.db).query(UploadBatch).order_by((UploadBatch.uploaded_at).desc()).all()
        chosen = ((request.args).get('batch') or 'latest')
        batch = None
        if chosen.isdigit():
            batch = (g.db).get(UploadBatch, int(chosen))
        if (batch is None):
            batch = (next((item for item in (batches) if item.is_latest), None) or (batches[0] if batches else None))
        if (batch is None):
            return render_template('sheet.html', title='ตาราง Excel', batch=None, batches=[], grid=None, check=None)
        path = _safe_stored_path(STORAGE, batch.stored_name)
        if path is None:
            flash('ไม่พบไฟล์ต้นฉบับบนเซิร์ฟเวอร์', 'error')
            return redirect(url_for('upload', batch=batch.id))
        grid = read_sheet_grid(path, ((request.args).get('sheet') or None))
        check = compare_sheet(g.db, batch, grid)
        parsed = parse_workbook(path)
        audit = next((sheet['audit'] for sheet in (parsed['sheets']) if (sheet['name'] == grid['name'])), None)
        if audit:
            if (audit['imported'] != check['lines']):
                (check['issues']).append(f"ตัวอ่านเห็น {(audit['imported'])} รายการ แต่ฐานข้อมูลมี {(check['lines'])} รายการ")
        return render_template('sheet.html', title='ตาราง Excel', batch=batch, batches=batches, grid=grid, check=check, audit=audit, show_hidden=((request.args).get('hidden') == '1'))
    excel_sheet = (app.get('/data/excel'))(excel_sheet)
    def upload():
        _allow('admin', 'sale')
        batches = (g.db).query(UploadBatch).order_by((UploadBatch.uploaded_at).desc()).limit(20).all()
        focus = None
        focus_id = (request.args).get('batch')
        if focus_id:
            if focus_id.isdigit():
                focus = (g.db).get(UploadBatch, int(focus_id))
        focus_tickets = 0
        if focus:
            focus_tickets = (g.db).query(Ticket).filter((Ticket.batch_id == focus.id)).count()
        return render_template('upload.html', title='นำเข้าไฟล์', batches=batches, focus=focus, focus_tickets=focus_tickets, schema_added=((app.config).get('SCHEMA_ADDED') or []))
    upload = (app.get('/upload'))(upload)
    def upload_post():
        _allow('admin', 'sale')
        check_csrf()
        upload_file = (request.files).get('file')
        streamed = ((request.form).get('progress') == '1')
        def reject(message):
            if streamed:
                return _import_events([{'step': 'error', 'message': message}])
            flash(message, 'error')
            return redirect(url_for('upload'))
        if upload_file:
            if (not upload_file.filename):
                return reject('เลือกไฟล์ Excel ก่อน')
        else:
            return reject('เลือกไฟล์ Excel ก่อน')
        if (not (upload_file.filename).lower().endswith('.xlsx')):
            return reject('ใช้ไฟล์ .xlsx จาก ERP')
        file_bytes = upload_file.read()
        filename = (Path(upload_file.filename)).name
        if len(file_bytes) > EXCEL_LIMIT:
            return reject('ไฟล์ใหญ่เกิน 40 MB')
        if not _is_xlsx_bytes(file_bytes):
            return reject('ไฟล์นี้ไม่ใช่ Excel .xlsx')
        actor = ((g.user).display_name if g.user else None)
        role = ((g.user).role if g.user else '')
        user_id = ((g.user).id if g.user else None)
        if streamed:
            return _import_stream(file_bytes, filename, actor, role, user_id, _client_ip())
        try:
            batch = ingest_file(g.db, file_bytes, filename, is_sample=False, uploaded_by=actor)
            _audit('import-file', f"#{(batch.id)} {(batch.original_name)}", f"{((batch.line_count or 0))} แถว · {((batch.drum_count or 0))} เที่ยวถัง", entity='batch', entity_id=batch.id, href=f"/upload?batch={(batch.id)}")
            notify_import(g.db, batch, skip_id=user_id)
            (g.db).commit()
        except Exception as exc:
            (g.db).rollback()
            return reject(_import_error(exc))
        flash('บันทึกไฟล์แล้ว และอัปเดตเที่ยวถังหมุนเวียน', 'ok')
        return redirect(url_for('upload', batch=batch.id))
    upload_post = (app.post('/upload'))(upload_post)
    def upload_delete(batch_id):
        _allow('admin', 'sale')
        check_csrf()
        batch = (g.db).get(UploadBatch, batch_id)
        if (not batch):
            abort(404)
        if (not _purge_ok(batch)):
            flash('ยืนยันไม่ครบ ยังไม่ลบรอบนี้', 'error')
            return redirect(url_for('upload', batch=batch.id))
        name = batch.original_name
        number = batch.id
        removed = delete_batch(g.db, batch)
        _audit('delete-batch', f"#{(number)} {(name)}", f"ลบเที่ยว {(removed)} เที่ยว", entity='batch', entity_id=number, href='/upload')
        (g.db).commit()
        flash(f'ลบไฟล์แล้ว พร้อมเที่ยว {(removed)} เที่ยว', 'ok')
        return redirect(url_for('upload'))
    upload_delete = (app.post('/upload/<int:batch_id>/delete'))(upload_delete)
    def upload_file(batch_id):
        _allow('admin', 'sale')
        batch = (g.db).get(UploadBatch, batch_id)
        if (not batch):
            abort(404)
        path = _safe_stored_path(STORAGE, batch.stored_name)
        if path is None:
            abort(404)
        return send_file(path, as_attachment=True, download_name=batch.original_name)
    upload_file = (app.get('/upload/<int:batch_id>/file'))(upload_file)
    def guide():
        if ((g.user).role in frozenset({'ship', 'customer'})):
            return redirect(url_for('field_board'))
        return render_template('guide.html', title='วิธีนับ')
    guide = (app.get('/guide'))(guide)
    def notifications():
        from services import notice_still_due
        face = {'ถึงคิวคลังตรวจจำนวน': ('wait', 'ต้องตรวจจำนวน'), 'ถึงคิวคนขับบันทึกถังคืน': ('wait', 'คนขับต้องบันทึก'), 'ถึงคิวลูกค้าตรวจรับ': ('wait', 'ลูกค้าต้องตรวจรับ'), 'ถึงคิวคลังรับถังคืน': ('wait', 'ต้องรับถังคืน'), 'ถึงคิวฝ่ายขายรับทราบปิดงาน': ('wait', 'รอรับทราบปิดงาน'), 'ปิดงานเที่ยวนี้แล้ว': ('done', 'ปิดงานแล้ว'), 'สาขาที่ส่งถูกแก้': ('info', 'สาขาถูกแก้'), 'ฝ่ายขายดึงเที่ยวกลับ': ('back', 'ถูกดึงกลับ'), 'เที่ยวถูกส่งกลับฝ่ายขาย': ('back', 'ส่งกลับฝ่ายขาย'), 'คนขับส่งกลับให้คลังตรวจใหม่': ('back', 'ส่งกลับให้คลัง'), 'เที่ยวถูกส่งกลับให้คนขับ': ('back', 'ส่งกลับคนขับ'), 'มีไฟล์แผนใหม่': ('file', 'ไฟล์แผนใหม่')}
        kind_face = {'trip': ('wait', 'เที่ยว'), 'file': ('file', 'ไฟล์แผน'), 'user': ('user', 'บัญชี'), 'stock': ('stock', 'การ์ด')}
        rows = (g.db).query(Notification).filter(Notification.user_id == (g.user).id).order_by(Notification.id.desc()).limit(80).all()
        linked = {row.ticket_id for row in rows if row.ticket_id}
        tickets = ({row.id: row for row in (g.db).query(Ticket).filter(Ticket.id.in_(linked)).all()} if linked else {})
        today = (datetime.now)().date()
        groups = []
        fresh = 0
        live = 0
        for row in rows:
            if (row.read_at is None):
                fresh += 1
            day = (row.created_at.date() if row.created_at else today)
            when = ('today' if (day == today) else ('yesterday' if (day == (today - timedelta(days=1))) else 'older'))
            if ((not groups) or (groups[-1]['day'] != day)):
                groups.append({'day': day, 'when': when, 'items': []})
            parts = [part.strip() for part in ((row.body or '').split('·')) if part.strip()]
            if ((len(parts) >= 2) and parts[1].startswith('DR-')):
                who = parts[0]
                meta = ' · '.join(parts[1:])
            else:
                who = row.title
                meta = (row.body or '')
            tone, label = face.get(row.title) or kind_face.get(row.kind, ('work', 'งาน'))
            due = notice_still_due(row, tickets.get(row.ticket_id))
            if due:
                live += 1
            groups[-1]['items'].append({'id': row.id, 'new': (row.read_at is None), 'live': due, 'time': (row.created_at.strftime('%H:%M') if row.created_at else ''), 'tone': tone, 'label': label, 'who': who, 'meta': meta})
            groups[-1]['has_live'] = (groups[-1].get('has_live') or due)
        return render_template('notifications.html', title='แจ้งเตือน', groups=groups, shown=len(rows), fresh=fresh, live=live)
    notifications = (app.get('/notifications'))(notifications)
    def notification_open(note_id):
        row = (g.db).get(Notification, note_id)
        if row:
            if (row.user_id != (g.user).id):
                abort(404)
        else:
            abort(404)
        if (row.read_at is None):
            row.read_at = datetime.now()
            (g.db).commit()
        target = (row.href or '')
        if target.startswith('/'):
            if (not target.startswith('//')):
                return redirect(target)
        return redirect(url_for('notifications'))
    notification_open = (app.get('/notifications/<int:note_id>/open'))(notification_open)
    def notifications_read():
        check_csrf()
        (g.db).query(Notification).filter(Notification.user_id == (g.user).id, Notification.read_at.is_(None)).update({Notification.read_at: datetime.now()}, synchronize_session=False)
        (g.db).commit()
        return redirect(url_for('notifications'))
    notifications_read = (app.post('/notifications/read-all'))(notifications_read)
    def audit():
        _allow('admin')
        action = ((request.args).get('action') or '').strip()
        role = ((request.args).get('role') or '').strip()
        q = ((request.args).get('q') or '').strip()
        def _day(name):
            raw = ((request.args).get(name) or '').strip()
            if (not raw):
                return None
            return (datetime.strptime)(raw, '%Y-%m-%d').date()
        try:
            date_from = _day('date_from')
            date_to = _day('date_to')
        except ValueError:
            date_from = None
            date_to = None
        query = (g.db).query(AuditLog).order_by(AuditLog.id.desc())
        if action:
            query = query.filter(AuditLog.action == action)
        if role:
            query = query.filter(AuditLog.role == role)
        if q:
            like = f"%{q}%"
            query = query.filter(or_(AuditLog.actor_name.like(like), AuditLog.target.like(like), AuditLog.note.like(like)))
        if date_from:
            query = query.filter(AuditLog.created_at >= datetime.combine(date_from, datetime.min.time()))
        if date_to:
            query = query.filter(AuditLog.created_at < datetime.combine((date_to + timedelta(days=1)), datetime.min.time()))
        page, pages, total, rows = paginate(query, per_page=30)
        start, end = page_bounds(page, total, 30)
        actions = [row[0] for row in (g.db).query(AuditLog.action).distinct().order_by(AuditLog.action).all() if row[0]]
        return render_template('audit.html', title='บันทึกการทำ', rows=rows, page=page, pages=pages, total=total, start=start, end=end, action=action, role=role, q=q, date_from=(date_from.isoformat() if date_from else ''), date_to=(date_to.isoformat() if date_to else ''), actions=actions, roles=ROLES)
    audit = (app.get('/audit'))(audit)
    def openings():
        _allow('admin', 'sale', 'sc')
        batches = (g.db).query(OpeningBatch).order_by(OpeningBatch.uploaded_at.desc(), OpeningBatch.id.desc()).limit(20).all()
        focus = None
        focus_id = (request.args).get('batch')
        if focus_id and str(focus_id).isdigit():
            focus = (g.db).get(OpeningBatch, int(focus_id))
        if focus is None:
            focus = next((item for item in batches if item.is_latest), None)
        page = pages = 1
        total = 0
        start = end = 0
        lines = []
        if focus:
            query = (g.db).query(OpeningLine).filter(OpeningLine.batch_id == focus.id).order_by(OpeningLine.excel_row, OpeningLine.id)
            page, pages, total, lines = paginate(query, per_page=40)
            start, end = page_bounds(page, total, 40)
        return render_template('openings.html', title='ยอดยกมา', batches=batches, focus=focus, lines=lines, page=page, pages=pages, total=total, start=start, end=end)
    openings = (app.get('/openings'))(openings)

    def openings_post():
        _allow('admin', 'sale', 'sc')
        check_csrf()
        upload_file = (request.files).get('file')
        if not upload_file or not upload_file.filename:
            flash('เลือกไฟล์ Excel ก่อน', 'error')
            return redirect(url_for('openings'))
        if not upload_file.filename.lower().endswith('.xlsx'):
            flash('ใช้ไฟล์ .xlsx ของรายงานยอดถังคงค้าง', 'error')
            return redirect(url_for('openings'))
        file_bytes = upload_file.read()
        if not file_bytes:
            flash('ไฟล์ว่าง', 'error')
            return redirect(url_for('openings'))
        if len(file_bytes) > EXCEL_LIMIT:
            flash('ไฟล์ใหญ่เกิน 40 MB', 'error')
            return redirect(url_for('openings'))
        if not _is_xlsx_bytes(file_bytes):
            flash('ไฟล์นี้ไม่ใช่ Excel .xlsx', 'error')
            return redirect(url_for('openings'))
        try:
            batch = ingest_opening(g.db, file_bytes, Path(upload_file.filename).name, uploaded_by=((g.user).display_name if g.user else None))
            _audit('import-opening', f"#{batch.id} {batch.original_name}", f"ณ {batch.as_of_date.isoformat()} · {batch.line_count} ลูกค้า · {qty_text(batch.drum_total)} ถัง", entity='opening', entity_id=batch.id, href=f"/openings?batch={batch.id}")
            (g.db).commit()
        except Exception as exc:
            (g.db).rollback()
            flash(f'อ่านไฟล์ไม่ได้: {exc}', 'error')
            return redirect(url_for('openings'))
        flash(f'ใช้ยอดยกมาแล้ว {batch.line_count} ลูกค้า รวม {qty_text(batch.drum_total)} ถัง ณ {batch.as_of_date.strftime("%d/%m/%Y")}', 'ok')
        return redirect(url_for('openings', batch=batch.id))
    openings_post = (app.post('/openings'))(openings_post)

    def openings_delete(batch_id):
        _allow('admin', 'sale', 'sc')
        check_csrf()
        batch = (g.db).get(OpeningBatch, batch_id)
        if not batch:
            abort(404)
        if ((request.form).get('confirm') != 'yes') or (((request.form).get('phrase') or '').strip() != str(batch.id)):
            flash('พิมพ์เลขรอบให้ตรงก่อนลบ', 'error')
            return redirect(url_for('openings', batch=batch.id))
        name = batch.original_name
        number = batch.id
        removed = delete_opening_batch(g.db, batch)
        _audit('delete-opening', f"#{number} {name}", f"เอายอดจากไฟล์ออก {removed} ราย", entity='opening', entity_id=number, href='/openings')
        (g.db).commit()
        flash(f'ลบรอบ #{number} แล้ว', 'ok')
        return redirect(url_for('openings'))
    openings_delete = (app.post('/openings/<int:batch_id>/delete'))(openings_delete)

    def openings_file(batch_id):
        _allow('admin', 'sale', 'sc')
        batch = (g.db).get(OpeningBatch, batch_id)
        if not batch:
            abort(404)
        path = _safe_stored_path(OPENING_DIR, batch.stored_name)
        if path is None:
            abort(404)
        return send_file(path, as_attachment=True, download_name=batch.original_name)

    openings_file = (app.get('/openings/<int:batch_id>/file'))(openings_file)

    def ticket_slip(ticket_id):
        try:
            return _ticket_slip(ticket_id)
        except (CsrfError, HTTPException):
            raise
        except Exception:
            db = getattr(g, 'db', None)
            if db is not None:
                db.rollback()
            return jsonify({'message': 'อ่านใบไม่สำเร็จ ลองเลือกภาพอีกครั้ง'}), 500

    def _ticket_slip(ticket_id):
        check_csrf()
        if (g.user).role not in {'admin', 'ship'}:
            abort(403)
        ticket = (g.db).get(Ticket, ticket_id)
        if not ticket or not can_see_ticket(g.user, ticket):
            abort(404)
        upload = (request.files).get('slip') or (request.files).get('photo')
        if not upload or not upload.filename:
            return jsonify({'message': 'เลือกภาพใบส่งสินค้าก่อน'}), 400
        prepared, reason = prepare_upload(upload, SLIP_FILE_LIMIT, images_only=True)
        if not prepared:
            if reason == 'big':
                return jsonify({'message': 'ภาพต้องไม่เกิน 12 MB'}), 400
            if reason == 'heic':
                return jsonify({'message': 'ไฟล์ HEIC จากไอโฟนใช้ไม่ได้ ให้เลือกภาพเป็น JPEG'}), 400
            if reason == 'empty':
                return jsonify({'message': 'ภาพว่าง'}), 400
            return jsonify({'message': 'ใช้ภาพ JPG, PNG หรือ WEBP'}), 400
        blob, ext = prepared
        photo = save_photo(g.db, ticket, blob, upload.filename, ext, kind='slip')
        (g.db).flush()
        from slip_read import read_slip
        from services import STATIC
        try:
            parsed = read_slip(STATIC / photo.rel_path)
        except Exception as exc:
            parsed = {'warnings': [str(exc) or 'อ่านภาพไม่ได้'], 'engine': '', 'do_number': '', 'doc_date': None, 'register_no': '', 'plate': '', 'reference_no': '', 'item_code': '', 'quantity': None, 'ref_document': '', 'ship_hint': ''}
        warnings = list(parsed.get('warnings') or [])
        if parsed.get('doc_date') and ticket.delivery_date and parsed['doc_date'] != ticket.delivery_date:
            warnings.append('วันที่บนใบไม่ตรงกับวันส่งของตั๋ว')
        if parsed.get('quantity') is not None and ticket.sent_qty is not None and Decimal(str(parsed['quantity'])) != Decimal(str(ticket.sent_qty)):
            warnings.append(f"จำนวนบนใบ {qty_text(parsed['quantity'])} ใบ ตั๋วนี้วางแผนไว้ {qty_text(ticket.sent_qty)} ใบ")
        record_mismatch(g.db, ticket, 'slip', 'quantity', parsed.get('quantity') or '', ticket.sent_qty or '')
        record_mismatch(g.db, ticket, 'slip', 'plate', parsed.get('plate') or '', ticket.plate or '')
        record_mismatch(g.db, ticket, 'slip', 'do_number', parsed.get('do_number') or '', ticket.do_number or '')
        capture = SlipCapture(
            ticket_id=ticket.id,
            photo_id=photo.id,
            created_by=(g.user).display_name,
            engine=(parsed.get('engine') or '')[:40] or None,
            do_number=(parsed.get('do_number') or '')[:40] or None,
            doc_date=parsed.get('doc_date'),
            register_no=(parsed.get('register_no') or '')[:40] or None,
            plate=(parsed.get('plate') or '')[:40] or None,
            reference_no=(parsed.get('reference_no') or '')[:80] or None,
            item_code=(parsed.get('item_code') or '')[:20] or None,
            quantity=parsed.get('quantity'),
            ref_document=(parsed.get('ref_document') or '')[:40] or None,
            ship_hint=(parsed.get('ship_hint') or '')[:255] or None,
            warning_text='\n'.join(warnings)[:2000] or None,
        )
        (g.db).add(capture)
        note = ' '.join(part for part in (f"DO {capture.do_number}" if capture.do_number else '', f"ทะเบียน {capture.plate}" if capture.plate else '', f"จำนวน {qty_text(capture.quantity)}" if capture.quantity is not None else '') if part)
        _audit('slip-read', ticket.ticket_no, (note or 'อ่านใบส่งแล้ว')[:500], entity='ticket', entity_id=ticket.id, href=f"/tickets/{ticket.id}")
        (g.db).commit()
        return jsonify({
            'photo': url_for('static', filename=photo.rel_path),
            'warnings': warnings,
            'fields': {
                'do_number': capture.do_number or '',
                'doc_date': capture.doc_date.isoformat() if capture.doc_date else '',
                'doc_date_text': thai_day(capture.doc_date) if capture.doc_date else '',
                'register_no': capture.register_no or '',
                'plate': capture.plate or '',
                'reference_no': capture.reference_no or '',
                'item_code': capture.item_code or '',
                'quantity': _plain_qty(capture.quantity),
                'ref_document': capture.ref_document or '',
                'unit': (parsed.get('unit') or '')[:12],
                'ship_hint': capture.ship_hint or '',
            },
        })
    ticket_slip = (app.post('/tickets/<int:ticket_id>/slip'))(ticket_slip)

    def ticket_plate(ticket_id):
        try:
            return _ticket_plate(ticket_id)
        except (CsrfError, HTTPException):
            raise
        except Exception:
            db = getattr(g, 'db', None)
            if db is not None:
                db.rollback()
            return jsonify({'message': 'อ่านทะเบียนไม่สำเร็จ ลองเลือกภาพอีกครั้ง'}), 500

    def _ticket_plate(ticket_id):
        check_csrf()
        if (g.user).role not in {'admin', 'sc'}:
            abort(403)
        ticket = (g.db).get(Ticket, ticket_id)
        if not ticket or not can_see_ticket(g.user, ticket):
            abort(404)
        upload = (request.files).get('plate') or (request.files).get('photo')
        if not upload or not upload.filename:
            return jsonify({'message': 'เลือกภาพทะเบียนรถก่อน'}), 400
        prepared, reason = prepare_upload(upload, SLIP_FILE_LIMIT, images_only=True)
        if not prepared:
            if reason == 'big':
                return jsonify({'message': 'ภาพต้องไม่เกิน 12 MB'}), 400
            if reason == 'heic':
                return jsonify({'message': 'ไฟล์ HEIC จากไอโฟนใช้ไม่ได้ ให้เลือกภาพเป็น JPEG'}), 400
            if reason == 'empty':
                return jsonify({'message': 'ภาพว่าง'}), 400
            return jsonify({'message': 'ใช้ภาพ JPG, PNG หรือ WEBP'}), 400
        blob, ext = prepared
        photo = save_photo(g.db, ticket, blob, upload.filename, ext, kind='plate')
        (g.db).flush()
        from slip_read import read_plate
        from services import STATIC
        try:
            parsed = read_plate(STATIC / photo.rel_path)
        except Exception as exc:
            parsed = {'plate': '', 'warnings': [str(exc) or 'อ่านภาพไม่ได้'], 'engine': ''}
        warnings = list(parsed.get('warnings') or [])
        plate = (parsed.get('plate') or '')[:40]
        record_mismatch(g.db, ticket, 'plate', 'plate', plate, ticket.plate or '')
        _audit('plate-read', ticket.ticket_no, (f"ทะเบียน {plate}" if plate else 'อ่านทะเบียนแล้ว')[:500], entity='ticket', entity_id=ticket.id, href=f"/tickets/{ticket.id}")
        (g.db).commit()
        return jsonify({
            'photo': url_for('static', filename=photo.rel_path),
            'warnings': warnings,
            'fields': {'plate': plate},
        })
    ticket_plate = (app.post('/tickets/<int:ticket_id>/plate'))(ticket_plate)

    def admin_transactions():
        _allow('admin')
        from models import TicketEvent, OpeningBalance, PeriodLock, CustomerBranch, DeliveryLine
        tab = (request.args.get('tab') or 'tickets').strip()
        if tab not in {'tickets', 'events', 'openings', 'locks', 'branches', 'lines'}:
            tab = 'tickets'
        q = (request.args.get('q') or '').strip()
        like = f"%{q}%" if q else ""
        counts = {
            'tickets': (g.db).query(func.count(Ticket.id)).scalar() or 0,
            'events': (g.db).query(func.count(TicketEvent.id)).scalar() or 0,
            'openings': (g.db).query(func.count(OpeningBalance.id)).scalar() or 0,
            'locks': (g.db).query(func.count(PeriodLock.id)).scalar() or 0,
            'branches': (g.db).query(func.count(CustomerBranch.id)).scalar() or 0,
            'lines': (g.db).query(func.count(DeliveryLine.id)).scalar() or 0,
        }
        if tab == 'tickets':
            query = (g.db).query(Ticket).order_by(Ticket.delivery_date.desc(), Ticket.id.desc())
            if q:
                query = query.filter(or_(Ticket.ticket_no.like(like), Ticket.customer_name.like(like), Ticket.bp_code.like(like), Ticket.order_raw.like(like), Ticket.plate.like(like), Ticket.do_number.like(like)))
        elif tab == 'events':
            query = (g.db).query(TicketEvent).order_by(TicketEvent.id.desc())
            if q:
                query = query.join(Ticket, Ticket.id == TicketEvent.ticket_id).filter(or_(Ticket.ticket_no.like(like), Ticket.customer_name.like(like), TicketEvent.actor_name.like(like), TicketEvent.note.like(like)))
        elif tab == 'openings':
            query = (g.db).query(OpeningBalance).order_by(OpeningBalance.as_of_date.desc(), OpeningBalance.id.desc())
            if q:
                query = query.filter(or_(OpeningBalance.bp_code.like(like), OpeningBalance.customer_name.like(like), OpeningBalance.created_by.like(like), OpeningBalance.note.like(like)))
        elif tab == 'locks':
            query = (g.db).query(PeriodLock).order_by(PeriodLock.through_date.desc(), PeriodLock.id.desc())
            if q:
                query = query.filter(or_(PeriodLock.bp_code.like(like), PeriodLock.locked_by.like(like), PeriodLock.note.like(like)))
        elif tab == 'branches':
            query = (g.db).query(CustomerBranch).order_by(CustomerBranch.bp_code, CustomerBranch.id)
            if q:
                query = query.filter(or_(CustomerBranch.bp_code.like(like), CustomerBranch.name.like(like)))
        else:
            query = (g.db).query(DeliveryLine).order_by(DeliveryLine.id.desc())
            if q:
                query = query.filter(or_(DeliveryLine.bp_code.like(like), DeliveryLine.customer_name.like(like), DeliveryLine.item_name.like(like), DeliveryLine.order_raw.like(like)))
        page, pages, total, rows = paginate(query, per_page=25)
        start, end = page_bounds(page, total, 25)
        return render_template('admin_transactions.html', title='แก้ไขรายการ (Admin)', tab=tab, q=q, counts=counts, rows=rows, page=page, pages=pages, total=total, start=start, end=end)
    admin_transactions = (app.get('/admin/transactions'))(admin_transactions)

    def admin_ticket_post(ticket_id):
        _allow('admin')
        check_csrf()
        ticket = (g.db).get(Ticket, ticket_id)
        if not ticket:
            abort(404)
        back = _safe_next(request.form.get('next')) or url_for('ticket_detail', ticket_id=ticket.id)
        error, changes = admin_update_ticket(g.db, ticket, request.form, actor_name=(g.user).display_name)
        if error:
            (g.db).rollback()
            flash(error, 'error')
            return redirect(back)
        reason = (request.form.get('reason') or request.form.get('note') or '').strip()
        summary = ' · '.join(changes) if changes else 'บันทึกข้อมูลตั๋ว'
        audit_note = f"{reason} ({summary})" if reason else summary
        _audit('admin-ticket-edit', ticket.ticket_no, audit_note[:1000], entity='ticket', entity_id=ticket.id, href=f"/tickets/{ticket.id}")
        (g.db).commit()
        flash(f'บันทึกการแก้ไขตั๋ว {ticket.ticket_no} แล้ว', 'ok')
        return redirect(back)
    admin_ticket_post = (app.post('/admin/tickets/<int:ticket_id>/edit'))(admin_ticket_post)

    def admin_event_post(event_id):
        _allow('admin')
        check_csrf()
        from models import TicketEvent
        event = (g.db).get(TicketEvent, event_id)
        if not event:
            abort(404)
        ticket = (g.db).get(Ticket, event.ticket_id)
        back = _safe_next(request.form.get('next')) or (url_for('ticket_detail', ticket_id=event.ticket_id) if event.ticket_id else url_for('admin_transactions', tab='events'))
        error = admin_update_event(g.db, event, request.form)
        if error:
            (g.db).rollback()
            flash(error, 'error')
            return redirect(back)
        _audit('admin-event-edit', ticket.ticket_no if ticket else f"Event #{event.id}", f"แก้ประวัติ #{event.id} ({event.action} · {event.actor_name or ''})", entity='ticket', entity_id=event.ticket_id or event.id, href=f"/tickets/{event.ticket_id}" if event.ticket_id else '/admin/transactions?tab=events')
        (g.db).commit()
        flash('บันทึกการแก้ไขประวัติแล้ว', 'ok')
        return redirect(back)
    admin_event_post = (app.post('/admin/events/<int:event_id>/edit'))(admin_event_post)

    def admin_event_delete(event_id):
        _allow('admin')
        check_csrf()
        from models import TicketEvent
        event = (g.db).get(TicketEvent, event_id)
        if not event:
            abort(404)
        ticket = (g.db).get(Ticket, event.ticket_id)
        back = _safe_next(request.form.get('next')) or (url_for('ticket_detail', ticket_id=event.ticket_id) if event.ticket_id else url_for('admin_transactions', tab='events'))
        t_no = ticket.ticket_no if ticket else f"#{event.ticket_id}"
        info = f"ลบประวัติ #{event.id} ({event.action} · {event.actor_name or ''})"
        t_id = event.ticket_id
        (g.db).delete(event)
        _audit('admin-event-delete', t_no, info, entity='ticket', entity_id=t_id or event_id, href=f"/tickets/{t_id}" if t_id else '/admin/transactions?tab=events')
        (g.db).commit()
        flash('ลบรายการประวัติแล้ว', 'ok')
        return redirect(back)
    admin_event_delete = (app.post('/admin/events/<int:event_id>/delete'))(admin_event_delete)

    def admin_opening_post(opening_id):
        _allow('admin')
        check_csrf()
        from models import OpeningBalance
        row = (g.db).get(OpeningBalance, opening_id)
        if not row:
            abort(404)
        back = _safe_next(request.form.get('next')) or url_for('stock_detail', bp_code=row.bp_code)
        old_qty = qty_text(row.qty)
        error = admin_update_opening(g.db, row, request.form)
        if error:
            (g.db).rollback()
            flash(error, 'error')
            return redirect(back)
        _audit('admin-opening-edit', row.bp_code, f"แก้ยอดยกมา ณ {row.as_of_date.isoformat()}: {old_qty} → {qty_text(row.qty)}", entity='opening', entity_id=row.bp_code, href=f"/stock/{row.bp_code}")
        (g.db).commit()
        flash('บันทึกการแก้ไขยอดยกมาแล้ว', 'ok')
        return redirect(back)
    admin_opening_post = (app.post('/admin/openings/<int:opening_id>/edit'))(admin_opening_post)

    def admin_opening_delete(opening_id):
        _allow('admin')
        check_csrf()
        from models import OpeningBalance
        row = (g.db).get(OpeningBalance, opening_id)
        if not row:
            abort(404)
        bp = row.bp_code
        back = _safe_next(request.form.get('next')) or url_for('stock_detail', bp_code=bp)
        info = f"ลบยอดยกมา ณ {row.as_of_date.isoformat()} จำนวน {qty_text(row.qty)} ({row.source})"
        (g.db).delete(row)
        _audit('admin-opening-delete', bp, info, entity='opening', entity_id=bp, href=f"/stock/{bp}")
        (g.db).commit()
        flash('ลบรายการยอดยกมาแล้ว', 'ok')
        return redirect(back)
    admin_opening_delete = (app.post('/admin/openings/<int:opening_id>/delete'))(admin_opening_delete)

    def admin_lock_post(lock_id):
        _allow('admin')
        check_csrf()
        from models import PeriodLock
        lock = (g.db).get(PeriodLock, lock_id)
        if not lock:
            abort(404)
        back = _safe_next(request.form.get('next')) or url_for('stock_detail', bp_code=lock.bp_code)
        error = admin_update_lock(g.db, lock, request.form)
        if error:
            (g.db).rollback()
            flash(error, 'error')
            return redirect(back)
        _audit('admin-lock-edit', lock.bp_code, f"แก้งวดปิดบัญชีถึง {lock.through_date.isoformat()} · {lock.note or ''}", entity='period', entity_id=lock.bp_code, href=f"/stock/{lock.bp_code}")
        (g.db).commit()
        flash('บันทึกการแก้ไขงวดปิดบัญชีแล้ว', 'ok')
        return redirect(back)
    admin_lock_post = (app.post('/admin/locks/<int:lock_id>/edit'))(admin_lock_post)

    def admin_lock_delete(lock_id):
        _allow('admin')
        check_csrf()
        from models import PeriodLock
        lock = (g.db).get(PeriodLock, lock_id)
        if not lock:
            abort(404)
        bp = lock.bp_code
        back = _safe_next(request.form.get('next')) or url_for('stock_detail', bp_code=bp)
        info = f"ปลดล็อกงวดที่ปิดถึง {lock.through_date.isoformat()}"
        (g.db).delete(lock)
        _audit('admin-lock-delete', bp, info, entity='period', entity_id=bp, href=f"/stock/{bp}")
        (g.db).commit()
        flash('ปลดล็อกงวดปิดบัญชีแล้ว', 'ok')
        return redirect(back)
    admin_lock_delete = (app.post('/admin/locks/<int:lock_id>/delete'))(admin_lock_delete)

    def admin_branch_post(branch_id):
        _allow('admin')
        check_csrf()
        from models import CustomerBranch
        branch = (g.db).get(CustomerBranch, branch_id)
        if not branch:
            abort(404)
        back = _safe_next(request.form.get('next')) or url_for('admin_transactions', tab='branches')
        new_name = ' '.join((request.form.get('name') or '').split())[:120]
        if not new_name:
            flash('ระบุชื่อสาขา', 'error')
            return redirect(back)
        new_key = branch_key(new_name)
        duplicate = next(
            (row for row in branches_for(g.db, branch.bp_code) if row.id != branch.id and branch_key(row.name) == new_key),
            None,
        )
        if duplicate is not None:
            flash('มีชื่อสาขานี้อยู่แล้วสำหรับลูกค้ารายนี้', 'error')
            return redirect(back)
        old_name = branch.name
        branch.name = new_name
        for t in (g.db).query(Ticket).filter_by(branch_id=branch.id).all():
            t.admin_note = new_name
        _audit('admin-branch-edit', branch.bp_code, f"แก้สาขา #{branch.id}: {old_name} → {new_name}", entity='branch', entity_id=branch.id, href=f"/stock/{branch.bp_code}")
        (g.db).commit()
        flash('บันทึกชื่อสาขาแล้ว', 'ok')
        return redirect(back)
    admin_branch_post = (app.post('/admin/branches/<int:branch_id>/edit'))(admin_branch_post)

    def admin_branch_delete(branch_id):
        _allow('admin')
        check_csrf()
        from models import CustomerBranch
        branch = (g.db).get(CustomerBranch, branch_id)
        if not branch:
            abort(404)
        bp = branch.bp_code
        back = _safe_next(request.form.get('next')) or url_for('admin_transactions', tab='branches')
        old_name = branch.name
        for t in (g.db).query(Ticket).filter_by(branch_id=branch.id).all():
            t.branch_id = None
        (g.db).delete(branch)
        _audit('admin-branch-delete', bp, f"ลบสาขา {old_name}", entity='branch', entity_id=branch_id, href=f"/stock/{bp}")
        (g.db).commit()
        flash('ลบสาขาแล้ว', 'ok')
        return redirect(back)
    admin_branch_delete = (app.post('/admin/branches/<int:branch_id>/delete'))(admin_branch_delete)

    def admin_line_post(line_id):
        _allow('admin')
        check_csrf()
        from models import DeliveryLine
        line = (g.db).get(DeliveryLine, line_id)
        if not line:
            abort(404)
        back = _safe_next(request.form.get('next')) or url_for('admin_transactions', tab='lines')
        error = admin_update_line(g.db, line, request.form)
        if error:
            (g.db).rollback()
            flash(error, 'error')
            return redirect(back)
        _audit('admin-line-edit', f"Line #{line.id}", f"{line.customer_name or ''} · {qty_text(line.qty)}", entity='line', entity_id=line.id, href='/admin/transactions?tab=lines')
        (g.db).commit()
        flash(f'บันทึกการแก้ไขแถวแผนส่ง #{line.id} แล้ว', 'ok')
        return redirect(back)
    admin_line_post = (app.post('/admin/lines/<int:line_id>/edit'))(admin_line_post)

    with Session() as db:
        seed_samples(db)
    return app

def _yard_item(row, orders):
    item = {
        'name': (row.get('name') or ''),
        'province': (row.get('province') or ''),
        'sent': (row.get('sent') or 0),
        'returned': (row.get('returned') or 0),
        'still_out': (row.get('still_out') or 0),
        'waiting': (row.get('waiting') or 0),
    }
    if orders:
        item['id'] = row.get('id')
        item['ticket_no'] = (row.get('ticket_no') or '')
        item['date_text'] = (row.get('date_text') or '')
        item['step'] = (row.get('step') or 1)
        item['step_label'] = (row.get('step_label') or '')
        return item
    item['bp'] = (row.get('bp') or '')
    item['trips'] = int(row.get('trips') or 0)
    item['open_trips'] = int(row.get('open_trips') or 0)
    return item

def _remember_serializer():
    return URLSafeTimedSerializer(SECRET_KEY, salt='drum200l-remember')

def _visit_serializer():
    return URLSafeTimedSerializer(SECRET_KEY, salt='drum200l-visit')

_INSIGHT_SKIP = (set() | set(frozenset({'แผนระบุให้เก็บถังเปล่า', 'TMS ยังเป็น New', 'ฝ่ายขายระงับเที่ยวนี้'})))

def _actionable(issues):
    return [issue for issue in issues if (issue['title'] not in _INSIGHT_SKIP)]

def _span_label(filters):
    from services import thai_day
    start = filters.get('date_from')
    end = filters.get('date_to')
    if start:
        if end:
            return f'{(thai_day(start))} – {(thai_day(end))}'
    if start:
        return f'ตั้งแต่ {(thai_day(start))}'
    if end:
        return f'ถึง {(thai_day(end))}'
    return 'ทุกวันที่ที่มีเที่ยว'

def _queue_count():
    user = getattr(g, 'user', None)
    if user:
        if ('db' not in g):
            return 0
    else:
        return 0
    if (user.role == 'admin'):
        return 0
    if (user.role == 'customer'):
        if (not user.bp_code):
            return 0
    steps = []
    for lane in field_roles(user):
        if (lane == 'done'):
            continue
        steps.extend((LANE_BY_ID[lane])[2])
    if (not steps):
        return 0
    query = (g.db).query((func.count)(Ticket.id)).filter((Ticket.step).in_(steps), (Ticket.dispatch == 'send'))
    if (user.role == 'customer'):
        query = query.filter((Ticket.bp_code == user.bp_code))
    if (user.role == 'sale'):
        query = (g.db).query((func.count)(Ticket.id)).filter((Ticket.step <= 2))
    return int((query.scalar() or 0))

def _read_remember():
    raw = (request.cookies).get('drum200l')
    if (not raw):
        return None
    try:
        user_id = (_remember_serializer()).loads(raw, max_age=2592000)
    except (BadSignature, SignatureExpired):
        return None
    if isinstance(user_id, int):
        return user_id
    return None

def _same_site_path(value):
    target = (value or '').strip()
    if target.startswith(('http://', 'https://')):
        parsed = urlparse(target)
        if (parsed.netloc != request.host):
            return None
        target = (parsed.path + (f'?{(parsed.query)}' if parsed.query else ''))
    return safe_local(target)

def csrf_token():
    if ('csrf' not in session):
        session['csrf'] = (secrets.token_hex)(16)
    return session['csrf']

class CsrfError(Exception):
    'The form was opened too long ago, or the session cookie was replaced.'

def check_csrf():
    token = ((request.form).get('csrf') or request.headers.get('X-CSRF-Token') or '')
    expected = session.get('csrf') or ''
    if not token or not expected or not secrets.compare_digest(token, expected):
        raise CsrfError()
    return None

def _apply_range(filters):
    latest = (g.db).query(UploadBatch).filter_by(is_latest=True).first()
    if latest:
        return resolve_range(filters, (date.today)(), (latest.report_from if latest else None), latest.report_to)
    return resolve_range(filters, (date.today)(), (latest.report_from if latest else None), None)

def parse_filters(args, batch='all', drum='recirc'):
    def as_date(value):
        if (not value):
            return None
        try:
            return (datetime.strptime)(value, '%Y-%m-%d').date()
        except ValueError:
            return None
    batch_value = (args.get('batch') or batch)
    if (batch_value not in frozenset({'latest', 'all'})):
        if (not (str(batch_value)).isdigit()):
            batch_value = batch
    drum_value = (args.get('drum') or drum)
    if (drum_value not in frozenset({'oil_200l', 'recirc', 'lecithin_200', 'all'})):
        drum_value = drum
    step = (args.get('step') or '')
    if step:
        if (not step.isdigit()):
            step = ''
    return {'batch': batch_value, 'drum': drum_value, 'province': (args.get('province') or ''), 'bp': (args.get('bp') or ''), 'family': (args.get('family') or ''), 'step': step, 'date_from': as_date(args.get('date_from')), 'date_to': as_date(args.get('date_to')), 'range': (args.get('range') or '').strip(), 'q': (args.get('q') or '').strip(), 'spot': (args.get('spot') if (args.get('spot') in {'waiting', 'still_out', 'returned', 'reject'}) else '')}

def crumbs(filters):
    spots = {'waiting': 'รอกรอก', 'still_out': 'อยู่ที่ลูกค้า', 'returned': 'รับกลับคลัง', 'reject': 'ตีคืนเต็มถัง'}
    items = [{'label': 'ทุกเที่ยว', 'href': keep(drop=['bp', 'family', 'province', 'step', 'q', 'spot'])}]
    if filters['family']:
        items.append({'label': filters['family'], 'href': keep(drop=['bp', 'province', 'step', 'spot'])})
    if filters['province']:
        items.append({'label': filters['province'], 'href': keep(drop=['bp', 'step', 'spot'])})
    if filters.get('spot') in spots:
        items.append({'label': spots[filters['spot']], 'href': keep(drop=['bp', 'step'])})
    if filters['bp']:
        items.append({'label': (filters.get('bp_name') or filters['bp']), 'href': keep(drop=['step'])})
    if filters['date_from'] and (filters['date_from'] == filters['date_to']):
        items.append({'label': (filters['date_from']).strftime('%d/%m/%Y'), 'href': keep(drop=[])})
    return items

def href_with(**changes):
    params = (request.args).to_dict(flat=True)
    for key, value in changes.items():
        if (value in (None, '')):
            params.pop(key, None)
            continue
        params[key] = value
    if params:
        return (request.path + ('?' + urlencode(params)))
    return (request.path + '')

def page_href(page):
    params = (request.args).to_dict(flat=True)
    params['page'] = page
    return ((request.path + '?') + urlencode(params))

def keep(drop=()):
    params = (request.args).to_dict(flat=True)
    for key in drop:
        params.pop(key, None)
    if params:
        return ('/?' + urlencode(params))
    return '/'

def page_arg(name='page'):
    try:
        return max(int(((request.args).get(name) or 1)), 1)
    except ValueError:
        return 1

def slice_rows(rows, page, per_page):
    total = len(rows)
    pages = max((((total + per_page) - 1) // per_page), 1)
    page = min(max(page, 1), pages)
    start = ((page - 1) * per_page)
    end = min((start + per_page), total)
    if (total == 0):
        return {'page': page, 'pages': pages, 'total': total, 'rows': rows[start:end], 'start': 0, 'end': end}
    return {'page': page, 'pages': pages, 'total': total, 'rows': rows[start:end], 'start': (start + 1), 'end': end}

def page_bounds(page, total, per_page=None):
    size = (per_page or PER_PAGE)
    if (not total):
        return (0, 0)
    start = (((page - 1) * size) + 1)
    return (start, min((page * size), total))

def page_window(page, pages, radius=2):
    if (pages <= 1):
        if (pages == 1):
            return [1]
        return []
    if (pages <= 7):
        return list(range(1, (pages + 1)))
    chosen = {1, pages}
    for number in range((page - radius), ((page + radius) + 1)):
        if 1 <= number <= pages:
            chosen.add(number)
    ordered = sorted(chosen)
    window = []
    previous = 0
    for number in ordered:
        if previous:
            if (number > (previous + 1)):
                window.append(0)
        window.append(number)
        previous = number
    return window

def pager_href(number, key='page'):
    params = (request.args).to_dict(flat=True)
    params[key] = number
    return ((request.path + '?') + urlencode(params))

def paginate(query, per_page=None, key='page'):
    size = (per_page or PER_PAGE)
    page = page_arg(key)
    total = query.count()
    pages = max((((total + size) - 1) // size), 1)
    page = min(page, pages)
    rows = (query.offset(((page - 1) * size))).limit(size).all()
    return (page, pages, total, rows)

def _lane_query(lane_id, steps):
    query = _scope_tickets((g.db).query(Ticket).filter((Ticket.step).in_(steps)))
    if (lane_id not in frozenset({'done', 'sale'})):
        query = query.filter((Ticket.dispatch == 'send'))
    return query

def _text_query(query, seek, province):
    if province:
        query = query.filter(Ticket.province == province)
    text = (seek or "").strip()
    if text:
        like = f"%{text}%"
        query = query.filter(or_(
            Ticket.customer_name.like(like),
            Ticket.ticket_no.like(like),
            Ticket.bp_code.like(like),
            Ticket.plate.like(like),
            Ticket.order_raw.like(like),
            Ticket.order_doc.like(like),
            Ticket.admin_note.like(like),
            Ticket.item_name.like(like),
            Ticket.do_number.like(like),
            Ticket.customer_po.like(like),
        ))
    return query

def _when_query(query, when, today):
    if when == "today":
        return query.filter(Ticket.delivery_date == today)
    if when == "overdue":
        return query.filter(or_(Ticket.delivery_date < today, Ticket.delivery_date.is_(None)))
    if when == "later":
        return query.filter(Ticket.delivery_date > today)
    return query.filter(or_(Ticket.delivery_date <= today, Ticket.delivery_date.is_(None)))

def _when_counts(query, today):
    row = query.order_by(None).with_entities(
        func.coalesce(func.sum(case((Ticket.delivery_date == today, 1), else_=0)), 0),
        func.coalesce(func.sum(case((or_(Ticket.delivery_date < today, Ticket.delivery_date.is_(None)), 1), else_=0)), 0),
        func.coalesce(func.sum(case((Ticket.delivery_date > today, 1), else_=0)), 0),
    ).one()
    today_n, overdue_n, later_n = int(row[0] or 0), int(row[1] or 0), int(row[2] or 0)
    return {"today": today_n, "overdue": overdue_n, "later": later_n, "due": today_n + overdue_n}

def _options():
    from services import filter_options
    return filter_options(g.db)

def _decimal_form(name):
    from decimal import Decimal
    from decimal import InvalidOperation
    raw = ((request.form).get(name) or '').strip()
    if (raw == ''):
        return None
    try:
        value = Decimal(raw)
    except InvalidOperation:
        raise ValueError
    if not value.is_finite():
        raise ValueError
    return value

def safe_local(value):
    target = (value or '').strip()
    if target.startswith('/'):
        if (not target.startswith('//')):
            if ('\\' in target):
                return None
        else:
            return None
    else:
        return None
    path = (target.split('?', 1))[0]
    if (not path.startswith('/login')):
        if (not path.startswith('/register')):
            if path.startswith('/logout'):
                return None
        else:
            return None
    else:
        return None
    return target

def _upload_history(db):
    batches = (db.query(UploadBatch)).order_by((UploadBatch.uploaded_at).asc(), (UploadBatch.id).asc()).all()
    counts = dict((db.query(Ticket.batch_id, (func.count)(Ticket.id))).group_by(Ticket.batch_id).all())
    history = []
    for batch in batches:
        history.append({'batch': batch, 'tickets': counts.get(batch.id, 0), 'file_ok': (STORAGE / (batch.stored_name or '')).is_file()})
    history.reverse()
    return history

def _active_upload(history, batch_filter):
    if (batch_filter == 'all'):
        return None
    if (batch_filter == 'latest'):
        return next((item for item in (history) if (item['batch']).is_latest), None)
    if (str(batch_filter)).isdigit():
        number = int(batch_filter)
        return next((item for item in (history) if ((item['batch']).id == number)), None)
    return None

def _allow(*roles):
    if ((g.user).role not in roles):
        abort(403)
        return None
    return None

def _purge_ok(batch):
    phrase = ((request.form).get('phrase') or '').strip()
    return (((request.form).get('confirm') == 'yes') and (((request.form).get('ack') == 'all') and (phrase == str(batch.id))))

def _landing(user):
    return url_for('today')

def _scope_tickets(query):
    if ((g.user).role != 'customer'):
        return query
    if (not (g.user).bp_code):
        return query.filter((Ticket.id == -1))
    return query.filter((Ticket.bp_code == (g.user).bp_code))

def _other_admins(except_id):
    return (g.db).query(User).filter((User.role == 'admin'), (User.active).is_(True), (User.id != except_id)).count()

MEMBER_PAGE = 20

def _member_like(value):
    cleaned = (value.replace('\\', '\\\\')).replace('%', '\\%').replace('_', '\\_')
    return f'%{(cleaned)}%'

def _member_href(q, role, page):
    args = {}
    if q:
        args['q'] = q
    if role:
        args['role'] = role
    if (page > 1):
        args['page'] = page
    return url_for('users', **args)

def _member_listing():
    q = ((request.args).get('q') or '').strip()
    role = ((request.args).get('role') or '').strip()
    if (role not in ROLES):
        role = ''
    try:
        page = int(((request.args).get('page') or 1))
    except ValueError:
        page = 1
    page = max(1, page)
    query = (g.db).query(User)
    if q:
        like = _member_like(q)
        query = query.filter(or_((User.display_name).like(like, escape='\\'), (User.username).like(like, escape='\\'), (User.bp_code).like(like, escape='\\')))
    if role:
        query = query.filter((User.role == role))
    total = query.count()
    pages = max(1, (((total + MEMBER_PAGE) - 1) // MEMBER_PAGE))
    page = min(page, pages)
    rows = (query.order_by(User.display_name, User.username)).offset(((page - 1) * MEMBER_PAGE)).limit(MEMBER_PAGE).all()
    window_end = min(pages, max((page + 2), 5))
    window_start = max(1, (window_end - 4))
    window_end = min(pages, (window_start + 4))
    return {'rows': rows, 'q': q, 'role': role, 'page': page, 'pages': pages, 'total': total, 'start': (0 if (total == 0) else (((page - 1) * MEMBER_PAGE) + 1)), 'end': min((page * MEMBER_PAGE), total), 'prev_url': (_member_href(q, role, (page - 1)) if (page > 1) else None), 'next_url': (_member_href(q, role, (page + 1)) if (page < pages) else None), 'page_links': [{'n': number, 'href': _member_href(q, role, number), 'on': (number == page)} for number in range(window_start, (window_end + 1))]}

def _users_redirect():
    q = ((request.form).get('back_q') or '').strip()
    role = ((request.form).get('back_role') or '').strip()
    if (role not in ROLES):
        role = ''
    try:
        page = int(((request.form).get('back_page') or 1))
    except ValueError:
        page = 1
    return redirect(_member_href(q, role, max(1, page)))

def _apply_member(person, form):
    name = (form.get('display_name') or '').strip()
    username = (form.get('username') or '').strip().lower()
    role = (form.get('role') or '').strip()
    if name:
        if (len(name) > 80):
            return 'กรอกชื่อที่แสดง'
    else:
        return 'กรอกชื่อที่แสดง'
    problem = _username_problem(username)
    if problem:
        return problem
    taken = (g.db).query(User).filter((User.username == username), (User.id != person.id)).first()
    if taken:
        return 'ชื่อผู้ใช้นี้ถูกใช้แล้ว'
    if (role not in ROLES):
        return 'เลือกบทบาท'
    if (person.id == (g.user).id):
        if (role != person.role):
            return 'เปลี่ยนบทบาทของตัวเองไม่ได้'
    if (person.role == 'admin'):
        if (role != 'admin'):
            if (_other_admins(person.id) < 1):
                return 'ต้องเหลือผู้ดูแลอย่างน้อยหนึ่งคน'
    active = ((form.get('active') == 'yes') or (person.id == (g.user).id))
    if (person.role == 'admin'):
        if (not active):
            if (_other_admins(person.id) < 1):
                return 'ปิดผู้ดูแลคนสุดท้ายไม่ได้'
    password = (form.get('password') or '')
    again = (form.get('again') or '')
    if (not password):
        if again:
            problem = _password_problem(password, again)
            if problem:
                return problem
            person.password_hash = hash_password(password)
    else:
        problem = _password_problem(password, again)
        if problem:
            return problem
        person.password_hash = hash_password(password)
    person.display_name = name
    person.username = username
    person.role = role
    if (role == 'customer'):
        raw = (form.get('bp_code') or '').strip()
        cleaned = _clean_bp(raw)
        if raw:
            if (not cleaned):
                return 'ไม่พบรหัสลูกค้านี้ในตั๋ว'
        person.bp_code = cleaned
    else:
        person.bp_code = None
    person.active = active
    return None

def _username_problem(username):
    plain = (username.replace('.', '')).replace('_', '').replace('-', '')
    if (not (len(username) < 3)):
        if (not (len(username) > 40)):
            if (not plain.isalnum()):
                return 'ชื่อผู้ใช้ใช้ตัวอักษร ตัวเลข จุด ขีด ความยาว 3 ถึง 40 ตัว'
        else:
            return 'ชื่อผู้ใช้ใช้ตัวอักษร ตัวเลข จุด ขีด ความยาว 3 ถึง 40 ตัว'
    else:
        return 'ชื่อผู้ใช้ใช้ตัวอักษร ตัวเลข จุด ขีด ความยาว 3 ถึง 40 ตัว'
    return None

def _password_problem(password, again):
    if (not password):
        return 'กรอกรหัสผ่าน'
    if (len(password) < 8):
        return 'รหัสผ่านอย่างน้อย 8 ตัว'
    if (password != again):
        return 'รหัสผ่านสองช่องไม่ตรงกัน'
    return None

def _new_user(form, public, first_admin):
    name = (form.get('display_name') or '').strip()
    username = (form.get('username') or '').strip().lower()
    password = (form.get('password') or '')
    again = (form.get('again') or '')
    if first_admin:
        role = 'admin'
    else:
        if public:
            role = (form.get('role') or '').strip()
            if (role not in PUBLIC_ROLES):
                return ('สมัครเองได้เฉพาะลูกค้าและขนส่ง', None)
        else:
            role = (form.get('role') or '').strip()
            if (role not in ROLES):
                return ('เลือกบทบาท', None)
    if name:
        if (len(name) > 80):
            return ('กรอกชื่อที่แสดง', None)
    else:
        return ('กรอกชื่อที่แสดง', None)
    problem = _username_problem(username)
    if problem:
        return (problem, None)
    problem = _password_problem(password, again)
    if problem:
        return (problem, None)
    if (g.db).query(User).filter_by(username=username).first():
        return ('ชื่อผู้ใช้นี้ถูกใช้แล้ว', None)
    return (None, User(username=username, display_name=name, password_hash=hash_password(password), role=role, active=(not public), created_at=(datetime.now)()))

def _customer_choices():
    from models import OpeningBalance
    found = {}
    rows = (
        (g.db).query(Ticket.bp_code, func.max(Ticket.customer_name))
        .filter(Ticket.bp_code.isnot(None))
        .group_by(Ticket.bp_code)
        .all()
    )
    for bp, name in rows:
        if bp:
            found[bp] = (name or bp)
    opening_rows = (
        (g.db).query(OpeningBalance.bp_code, func.max(OpeningBalance.customer_name))
        .filter(OpeningBalance.bp_code.isnot(None))
        .group_by(OpeningBalance.bp_code)
        .all()
    )
    for bp, name in opening_rows:
        if bp and bp not in found:
            found[bp] = (name or bp)
    return sorted(found.items(), key=(lambda item: item[1]))

def _clean_bp(value):
    from models import OpeningBalance
    bp = (value or '').strip()
    if not bp:
        return None
    if (g.db).query(Ticket.id).filter(Ticket.bp_code == bp).first() is not None:
        return bp
    if (g.db).query(OpeningBalance.id).filter(OpeningBalance.bp_code == bp).first() is not None:
        return bp
    return None

def _is_xlsx_bytes(data):
    return bool(data) and (data.startswith(b'PK\x03\x04') or data.startswith(b'PK\x05\x06'))

def _safe_stored_path(base_dir, stored_name):
    name = (stored_name or '').strip()
    if not name or name in {'.', '..'}:
        return None
    root = base_dir.resolve()
    candidate = (base_dir / name).resolve()
    if root not in candidate.parents or not candidate.is_file():
        return None
    return candidate

def _safe_next(value):
    target = (value or '').strip()
    if not target.startswith('/') or target.startswith('//') or '\\' in target:
        return None
    path = (target.split('?', 1))[0].split('#', 1)[0]
    if path.startswith(('/field/', '/tickets/', '/stock/', '/admin/', '/insights')):
        return target
    return None

def _import_error(exc):
    text = str(exc)
    if ('not a zip file' in text.lower()):
        text = 'ไฟล์นี้ไม่ใช่ Excel .xlsx'
    return f'อ่านไฟล์ไม่ได้: {(text)}'

def _import_events(events):
    import json
    body = ''.join(((json.dumps(event, ensure_ascii=False) + '\n') for event in (events)))
    return Response(body, mimetype='application/x-ndjson', headers={'Cache-Control': 'no-cache'})

def _import_stream(file_bytes, filename, actor, role, user_id=None, ip=""):
    import json
    import queue
    import threading
    updates = queue.Queue()
    def work():
        db = Session()
        try:
            batch = ingest_file(db, file_bytes, filename, is_sample=False, uploaded_by=actor, progress=updates.put)
            write_audit(db, actor, role, 'import-file', f"#{(batch.id)} {(batch.original_name)}", f"{((batch.line_count or 0))} แถว · {((batch.drum_count or 0))} เที่ยวถัง", user_id=user_id, entity='batch', entity_id=batch.id, href=f"/upload?batch={(batch.id)}", ip=ip)
            notify_import(db, batch, skip_id=user_id)
            db.commit()
            updates.put({'step': 'done', 'batch': batch.id, 'rows': (batch.line_count or 0), 'drums': (batch.drum_count or 0)})
        except Exception as exc:
            db.rollback()
            updates.put({'step': 'error', 'message': _import_error(exc)})
        db.close()
        updates.put(None)
        return None
    (threading.Thread(target=work, daemon=True)).start()
    def generate():
        while True:
            event = updates.get()
            if (event is None):
                return None
            if (event.get('step') == 'done'):
                event['redirect'] = url_for('upload', batch=event['batch'], saved=1)
            yield (json.dumps(event, ensure_ascii=False) + '\n')
    return Response(stream_with_context(generate()), mimetype='application/x-ndjson', headers={'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no'})

def _plain_qty(value):
    if value is None:
        return ''
    number = Decimal(str(value))
    if number == number.to_integral_value():
        return str(int(number))
    return format(number, 'f')

def _field_role_for_step(step):
    return {3: 'out', 4: 'driver', 5: 'customer', 6: 'in'}.get(step, 'out')

def _lane_match(ticket, lane_id, steps):
    if (ticket.step not in steps):
        return False
    if (lane_id in frozenset({'done', 'sale'})):
        return True
    return (ticket.dispatch == 'send')

def _brought_forward(card, ticket):
    if (card.get('opening_qty') is None):
        if (not card.get('opening')):
            return None
    from decimal import Decimal
    from services import drums_left
    if (card.get('opening_qty') is not None):
        running = Decimal(str(card['opening_qty']))
    else:
        running = Decimal(str((card['opening']).qty))
    for row in card['rows']:
        if (row['kind'] != 'trip'):
            continue
        other = row['ticket']
        if (other.id == ticket.id):
            return running
        left = drums_left(other)
        if (left is None):
            return None
        running = (running + left)
    return None

app = create_app()

# rules-reload
if (__name__ == '__main__'):
    app.run(host='0.0.0.0', port=5088, debug=FLASK_DEBUG, threaded=True, reloader_type='stat', exclude_patterns=['*uploads*', '*storage*', '*__pycache__*'])
