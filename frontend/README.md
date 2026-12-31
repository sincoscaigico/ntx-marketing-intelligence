# NTX Frontend (React 18 + TypeScript 5 + Vite 5)

Giao diện web cho nền tảng NTX gồm website công khai (Trang chủ, Về chúng tôi, 9 Dịch vụ, Dự án, Liên hệ / Đăng ký tư vấn B2B) và khu vực nội bộ theo 4 vai trò RBAC (`MARKETING_ANALYST`, `SALES_MANAGER`, `SALES_STAFF`, `ADMIN`).

## Lệnh phát triển & đóng gói

```powershell
npm install
$env:VITE_API_BASE_URL="http://127.0.0.1:8001/api/v1"
npm run dev      # Chạy máy chủ phát triển tại http://localhost:5173
npm run build    # Kiểm tra TypeScript (tsc -b) và đóng gói Vite
npm run preview  # Xem trước bản build
```

Cấu hình địa chỉ API qua biến môi trường `VITE_API_BASE_URL` (mẫu trong `.env.example`).

## Kiểm thử giao diện ngoại tuyến

```powershell
node --test tests/ac02-u1-auth-offline.test.mjs
node --test tests/ac02-u4-contracts-offline.test.mjs
node --test tests/ac02-ml-offline.test.mjs
node tests/verify_phase3g3d.mjs
```
