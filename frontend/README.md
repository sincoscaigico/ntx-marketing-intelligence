# NTX Frontend (React 18 + TypeScript + Vite)

Giao diện web cho nền tảng NTX gồm website công khai (Giới thiệu, Dịch vụ, Dự án, Liên hệ / Tư vấn B2B) và khu vực quản trị nội bộ theo 4 vai trò RBAC.

## Lệnh cơ bản

```bash
npm install
npm run dev      # Chạy máy chủ phát triển tại http://localhost:5173
npm run build    # Kiểm tra TypeScript (tsc -b) và đóng gói Vite
npm run preview  # Xem trước bản build
```

Cấu hình địa chỉ API qua biến môi trường `VITE_API_BASE_URL` (mẫu trong `.env.example`).
