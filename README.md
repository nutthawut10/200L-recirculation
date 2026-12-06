# 200L Recirculation Drum Tracking System

ระบบติดตามและควบคุมถังหมุนเวียน 200 ลิตร (Stock Card & Yard Workflow) พัฒนาด้วย Python Flask และ MySQL

[ภาษาไทย](#-ภาษาไทย) · [English](#-english)

![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)
![Flask](https://img.shields.io/badge/Flask-3.1-000000?logo=flask&logoColor=white)
![SQLAlchemy](https://img.shields.io/badge/SQLAlchemy-2.0-D71F00)
![MySQL](https://img.shields.io/badge/MySQL-8.0-4479A1?logo=mysql&logoColor=white)

![Dashboard Overview](static/guide/app/home.png)

---

## ภาษาไทย

### ที่มาและภาพรวม

โปรเจกต์นี้สร้างขึ้นเพื่อแก้ปัญหาการติดตาม **ถังน้ำมัน / ถังเคมีขนาด 200 ลิตรแบบหมุนเวียน** ที่ส่งออกไปให้ลูกค้าแล้วต้องตามเก็บถังเปล่ากลับเข้าคลัง เดิมทีมงานต้องไล่เช็กยอดจากไฟล์แผนส่ง Excel คู่กับเอกสารกระดาษหน้างาน ทำให้ยอดค้างที่ลูกค้าคลาดเคลื่อนและตามเช็กย้อนหลังได้ยาก

ระบบนี้เชื่อมการทำงานตั้งแต่ขั้นตอนนำเข้าแผนส่งจาก ERP ไปจนถึงหน้างานคลังสินค้า พนักงานขับรถ ลูกค้าตรวจรับ และปิดยอดการ์ดถัง (Stock Card) ไว้ในเว็บเดียว รองรับทั้งการใช้งานบนคอมพิวเตอร์ในสำนักงานและมือถือหน้างาน

### ความสามารถหลัก

- **นำเข้าแผนส่งจาก ERP (`parser.py`)** — อ่านไฟล์ Excel แผนจัดส่งแบบหลายหมวดสินค้าที่มีแถวสรุปและบรรทัดต่อเนื่องอัตโนมัติ แยกเฉพาะรายการถังหมุนเวียน 200 ลิตร และออกตั๋วงาน (Ticket) ให้แต่ละเที่ยวทันที
- **เวิร์กโฟลว์หน้างาน 8 ขั้นตอน (`auth.py`, `/field`)** — แบ่งคิวงานตามบทบาทตั้งแต่ฝ่ายขายส่งต่อแผน, คลังจ่ายของ (SC Out), พขร. บันทึกถังเปล่าที่ลูกค้าคืน, ลูกค้าตรวจรับ, คลังรับถังคืน (SC In) ไปจนถึงแจ้งปิดงาน
- **อ่านใบส่งสินค้าและทะเบียนรถด้วย OCR (`slip_read.py`, `ocr_win.ps1`)** — ใช้ RapidOCR (ONNX Runtime) พร้อมระบบสำรองผ่าน Windows OCR ช่วยดึงเลขที่ DO วันที่ จำนวนถัง และป้ายทะเบียนไทยจากภาพถ่ายหน้างาน และแจ้งเตือนเมื่อค่าที่อ่านได้ไม่ตรงกับตั๋ว
- **การ์ดถังรายลูกค้าและการปิดงวด (`opening_parser.py`)** — คำนวณยอดคงค้างสะสม (`ยอดยกมา + ส่งออก - รับคืน`) รองรับการนำเข้าไฟล์ยอดถังคงค้าง (8.1.1) หรือคีย์ยอดนับจริงหน้างาน พิมพ์ใบแจ้งยอด (Statement) และล็อกงวดบัญชี (Period Lock) เพื่อป้องกันการแก้ไขย้อนหลังโดยไม่ระบุเหตุผล
- **แดชบอร์ด จุดผิดปกติ และ SLA** — แสดงภาพรวมการส่ง-รับคืนรายวัน สถานะถังค้างตามลูกค้าและจังหวัด พร้อมหน้าแจ้งเตือนจุดผิดปกติ เช่น ลูกค้าที่ยังไม่มีการนับยอดยกมา เที่ยวที่สถานะ ERP ผิดปกติ หรือถังที่ค้างเกินกำหนด SLA
- **รายงานและสิทธิ์ผู้ใช้** — แบ่งสิทธิ์ 5 ระดับ (`admin`, `sale`, `sc`, `ship`, `customer`) มีบันทึกการใช้งาน (Audit Log) การแจ้งเตือนในระบบ และส่งออกรายงานเป็นไฟล์ Excel

### ขั้นตอนการทำงานของตั๋ว (8-Step Workflow)

```mermaid
flowchart LR
    S1["1-2. ฝ่ายขาย\nนำเข้าแผน / ส่งต่อคลัง"] --> S3["3. SC จ่าย\nตรวจถังก่อนรถออก"]
    S3 --> S4["4. ขนส่ง (พขร.)\nบันทึกถังเปล่าที่ลูกค้าคืน"]
    S4 --> S5["5. ลูกค้า\nตรวจรับยอดและลงชื่อ"]
    S5 --> S6["6. SC รับคืน\nรับถังเข้าคลัง / แยกถังเสีย"]
    S6 --> S7["7-8. ปิดงาน\nแจ้งฝ่ายขายและลูกค้า"]
```

### ตัวอย่างหน้าจอระบบ

| หน้างาน & บอร์ดคิวงาน (Field Board) | ตั๋วงาน 8 ขั้นตอน (Trip Ticket) |
| :---: | :---: |
| ![Field Board](static/guide/app/field-sale.png) | ![Trip Ticket](static/guide/app/ticket.png) |

| การ์ดถังรายลูกค้า (Stock Card) | จุดผิดปกติที่ต้องตรวจ (Insights & Anomalies) |
| :---: | :---: |
| ![Stock Card](static/guide/app/stock.png) | ![Insights](static/guide/app/insights.png) |

| รายงานสถานะถังและส่งออก Excel (Report) | นำเข้าและตรวจไฟล์แผนส่ง (ERP Plan Import) |
| :---: | :---: |
| ![Report](static/guide/app/report.png) | ![Files](static/guide/app/files.png) |

### การติดตั้งและรันใช้งาน

1. **โคลนโปรเจกต์และติดตั้งไลบรารี**
   ```bash
   git clone https://github.com/nutthawut10/200L-recirculation.git
   cd 200L-recirculation
   python -m venv .venv
   # Windows PowerShell
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```

2. **ตั้งค่าฐานข้อมูล MySQL**
   คัดลอกไฟล์ `.env.example` เป็น `.env` แล้วแก้ไขค่าการเชื่อมต่อฐานข้อมูลให้ตรงกับเครื่องของคุณ:
   ```bash
   cp .env.example .env
   ```
   ```env
   DB_HOST=localhost
   DB_PORT=3306
   DB_USER=root
   DB_PASSWORD=your_mysql_password
   DB_NAME=drum_200l_recirc
   SECRET_KEY=change-this-to-a-random-secret-key
   ```
   *(สร้าง Database เปล่าใน MySQL ตามชื่อ `DB_NAME` ไว้ก่อน ตารางและ Index ทั้งหมดจะถูกสร้างอัตโนมัติเมื่อเปิดแอปครั้งแรกผ่าน `ensure_schema()`)*

3. **เริ่มรันเซิร์ฟเวอร์**
   ```bash
   python app.py
   ```
   เปิดเบราว์เซอร์ไปที่ `http://localhost:5088`

---

## English

### Overview

This web application manages the full lifecycle of **200-liter recirculating drums**—from importing ERP delivery plans and dispatching trucks at the yard, to tracking empty drum returns, customer sign-offs, and maintaining a reconciled per-customer **Stock Card**.

It was built to replace manual spreadsheet reconciliation and paper yard slips with a single mobile-friendly workflow shared across Sales, Supply Chain / Warehouse (SC), Drivers, and Customers.

### Key Features

- **ERP Delivery Plan Parser (`parser.py`)** — Reads multi-section ERP Excel exports (handling stacked product headers, continuation rows, and subtotal lines), classifies 200L recirculation drums, and generates trip tickets automatically.
- **8-Step End-to-End Circulation Workflow (`auth.py`)** — Role-based queue board covering Sales release, Warehouse dispatch (`SC Out`), Driver empty-drum pickup logging, Customer verification, Warehouse return check-in (`SC In`), and trip closure.
- **Delivery Order & Thai Plate OCR (`slip_read.py`, `ocr_win.ps1`)** — Uses `rapidocr-onnxruntime` with a Windows OCR fallback to extract DO numbers, dates, quantities, and Thai license plates from field photos, automatically flagging mismatches against ticket data.
- **Customer Stock Card & Period Locking (`opening_parser.py`)** — Computes running drum balances (`Opening + Sent - Returned`), imports opening-balance reports (8.1.1) or physical counts, generates printable customer statements, and supports period locking with mandatory audit notes.
- **Dashboard, Anomaly Insights & SLA Tracking** — Interactive charts showing daily dispatch vs. return, drum location breakdown, aging/overdue balances by province route bands, and actionable anomaly queues (missing opening balances, blocked/in-process ERP orders).
- **Role-Based Access & Audit Trail** — Five built-in roles (`admin`, `sale`, `sc`, `ship`, `customer`), CSRF protection, in-app notifications, full audit logs, and Excel report exports.

### Project Structure

```text
200L-recirculation/
├── app.py              # Flask application factory, routes, and API endpoints
├── auth.py             # Role definitions, permissions, and lane routing
├── config.py           # Environment loader and SQLAlchemy DB URL config
├── db.py               # Engine setup, auto-migration patches, and indexes
├── models.py           # SQLAlchemy ORM models (Tickets, Stock Card, OCR, SLA, Audit)
├── services.py         # Business logic for stock cards, reports, dashboard, and tickets
├── parser.py           # ERP delivery plan Excel parser
├── opening_parser.py   # Customer opening balance (8.1.1) Excel parser
├── slip_read.py        # Delivery slip & Thai license plate OCR processor
├── ocr_win.ps1         # Windows native OCR fallback script
├── templates/          # Jinja2 HTML templates (desktop & mobile yard views)
├── static/             # CSS, JS (Chart.js, yard/slip helpers), and guide assets
├── .env.example        # Sample environment configuration
└── requirements.txt    # Python dependencies
```

### Tech Stack

- **Backend:** Python 3, Flask 3.1, SQLAlchemy 2.0, PyMySQL
- **Database:** MySQL (with automatic schema patching and indexing in `db.py`)
- **Excel & Imaging / OCR:** `openpyxl`, `Pillow`, `rapidocr-onnxruntime`, Windows OCR (`ocr_win.ps1`)
- **Frontend:** Jinja2 Templates, Vanilla JS, Chart.js, Responsive CSS

### Quick Start

1. **Clone and install dependencies**
   ```bash
   git clone https://github.com/nutthawut10/200L-recirculation.git
   cd 200L-recirculation
   python -m venv .venv
   # Windows PowerShell
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```

2. **Configure environment variables**
   Copy `.env.example` to `.env` and fill in your MySQL credentials:
   ```env
   DB_HOST=localhost
   DB_PORT=3306
   DB_USER=root
   DB_PASSWORD=your_mysql_password
   DB_NAME=drum_200l_recirc
   SECRET_KEY=change-this-to-a-random-secret-key
   ```
   Make sure the MySQL database (`DB_NAME`) exists. Tables and indexes are created automatically on startup.

3. **Run the application**
   ```bash
   python app.py
   ```
   The app starts on `http://localhost:5088`.
