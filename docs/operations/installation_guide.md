# Installation, Demo Setup & Local Runtime Guide

**Version:** 2.0  
**Last updated:** 2026-11-19  
**Status:** APPROVED & RUNTIME VERIFIED  
**Source of truth:** [Marketing Intelligence System Brief](../Marketing_Intelligence_System_Brief_for_Codex_Antigravity_v1.md) • [Recovery & Release Report](../recovery_release_report.md)

---

## 1. Môi Trường Thực Thi Đã Xác Minh (Verified Environment)

| Thành phần | Phiên bản / Đường dẫn đã xác minh | Trạng thái |
| :--- | :--- | :---: |
| **Hệ điều hành** | Windows 10/11 (PowerShell) | **RUNTIME VERIFIED** |
| **Python Interpreter** | Python `3.11.9` (`.venv-codex311\Scripts\python.exe`) | **RUNTIME VERIFIED** |
| **Backend Packages** | FastAPI `0.162.5`, SQLAlchemy `2.1.8`, Pydantic `2.14.3`, Pandas `3.1.1`, NumPy `2.4.6`, Scikit-learn `1.9.1`, SciPy `1.17.1`, Joblib `1.6.0`, Alembic `1.20.1`, Pytest `9.2.0` (`pip check`: `No broken requirements found`) | **RUNTIME VERIFIED** |
| **Frontend Runtime** | Node.js `v24.22.1`, npm `11.19.1`, TypeScript `~5.6.2`, Vite `5.4.21` (`npm run build`: `0 errors`) | **RUNTIME VERIFIED** |
| **Primary Database** | `backend/platform.db` (SHA-256: `C3352328D4734DA47FD87033DEAEA6FE000AF3B3710FE079B1826BB48EE094A6` — **Bảo toàn nguyên vẹn, không dùng cho thử nghiệm/demo**) | **HASH VERIFIED** |
| **Demo Database** | `backend/demo_platform.db` (Khởi tạo tự động qua `backend/scripts/prepare_demo_database.py`) | **RUNTIME VERIFIED** |
| **ML Artifact (`v2.0.0`)** | `backend/artifacts/ml/campaign_ml_bundle_v2.joblib` (`86CA83D19D4F6BA5C6EB64065C2911A84D80000A56AA514FD27EE5CD07F349BE`), khớp 100% với `model_metadata_v2.json` | **HASH & RUNTIME VERIFIED** |

---

## 2. Quy Trình Khởi Tạo Database Demo Cô Lập (`backend/demo_platform.db`)

Tuyệt đối không chạy thử nghiệm hoặc demo trực tiếp trên `backend/platform.db`. Sử dụng script `prepare_demo_database.py` để tạo mới file `backend/demo_platform.db` độc lập:

```powershell
Set-Location C:\Users\Asus\Desktop\marketing-intelligence-platform
if (Test-Path backend\demo_platform.db) { Remove-Item backend\demo_platform.db -Force }
.\.venv-codex311\Scripts\python.exe backend\scripts\prepare_demo_database.py
```

Script này thực hiện tuần tự:
1. Kiểm tra an toàn để đảm bảo đích đến không phải là `backend/platform.db`.
2. Chạy Alembic migrations (`0001_initial_campaign_schema` + `0002_auth_and_crm_schema`) lên `head`.
3. Nạp chuẩn 1.872 bản ghi chiến dịch (36 cấu hình × 52 tuần, `2024-08-04` → `2025-07-27`) từ `data/raw/Coffeeshop_Personalization_Campaign_Data.csv`.
4. Khởi tạo 6 vai trò RBAC (`CUSTOMER`, `SALES_STAFF`, `SALES_MANAGER`, `ADMIN`, `MARKETING_ANALYST`, `MARKETING_MANAGER`), 9 dịch vụ tư vấn và các tài khoản demo có kiểm soát.

---

## 3. Khởi Động Backend & Frontend Để Trình Diễn (Demo)

### 3.1 Khởi động Backend FastAPI (Cổng `8000`)

Mở cửa sổ PowerShell thứ nhất tại thư mục gốc dự án:

```powershell
Set-Location C:\Users\Asus\Desktop\marketing-intelligence-platform
$env:DATABASE_URL="sqlite:///C:/Users/Asus/Desktop/marketing-intelligence-platform/backend/demo_platform.db"
$env:MIP_JWT_SECRET_KEY="mip-controlled-demo-verified-high-entropy-secret-key-2026-release"
$env:MIP_ENV="development"

.\.venv-codex311\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
```

- Health Check: `http://127.0.0.1:8000/health` → `{"status":"healthy","database":"connected","app_name":"Marketing Intelligence Platform"}`
- Swagger UI: `http://127.0.0.1:8000/docs`

### 3.2 Khởi động Frontend React + Vite (Cổng `5173`)

Mở cửa sổ PowerShell thứ hai:

```powershell
Set-Location C:\Users\Asus\Desktop\marketing-intelligence-platform\frontend
npm run dev -- --host 127.0.0.1 --port 5173
```

- Giao diện ứng dụng: **`http://127.0.0.1:5173`**

---

## 4. Chạy Kiểm Thử Tự Động (117/117 Tests) & Build Production

Toàn bộ bộ kiểm thử tự động sử dụng SQLite in-memory (`StaticPool`) và thư mục tạm `tmp_path`, kèm chốt chặn `block_app_database_access` trong `tests/conftest.py` nên không bao giờ ghi vào `backend/platform.db`, dataset gốc hay ML artifacts:

```powershell
Set-Location C:\Users\Asus\Desktop\marketing-intelligence-platform
.\.venv-codex311\Scripts\python.exe -m pytest -v
```

Kiểm tra biên dịch TypeScript và đóng gói Production Frontend:

```powershell
Set-Location C:\Users\Asus\Desktop\marketing-intelligence-platform\frontend
npm run build
```

---

## 5. Xử Lý Sự Cố Thường Gặp (Troubleshooting)

| Triệu chứng | Nguyên nhân | Cách khắc phục an toàn |
| :--- | :--- | :--- |
| Lỗi `MIP_JWT_SECRET_KEY` khi khởi động ở `production` | Hệ thống fail-closed khi `MIP_ENV=production` mà không khai báo khóa ký JWT đủ độ dài (>= 32 ký tự). | Đặt biến môi trường `$env:MIP_JWT_SECRET_KEY` với chuỗi bí mật >= 32 ký tự không nằm trong danh sách khóa yếu. |
| API ML / What-If trả về `503 Service Unavailable` (`MODEL_UNAVAILABLE`) | Thiếu hoặc hỏng file `campaign_ml_bundle_v2.joblib` / `model_metadata_v2.json`. Hệ thống không tự train trên request API (`ML-03`). | Kiểm tra lại cặp file `v2` trong `backend/artifacts/ml/` hoặc chạy CLI huấn luyện offline `.\.venv-codex311\Scripts\python.exe ml\train_production_models.py`. |
| API đăng nhập trả về `429 Too Many Requests` | Nhập sai mật khẩu quá 5 lần liên tiếp trong vòng 60 giây (cơ chế chống Brute-Force). | Chờ 60 giây hoặc kiểm tra đúng mật khẩu demo `Mip@2026`. |
| Giao diện Marketing Intelligence hoặc CRM báo `RBAC ENFORCEMENT` | Tài khoản hiện tại không thuộc vai trò được phép truy cập Workspace đó. | Sử dụng bộ chọn vai trò ở góc phải trên cùng (hoặc nút chuyển nhanh trên thẻ RBAC) để đăng nhập đúng vai trò được phép. |
