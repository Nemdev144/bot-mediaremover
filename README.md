<p align="center"><img src="assets/avatar.jpg" width="120" alt="MediaRemover"></p>
<h1 align="center">MediaRemover Bot</h1>
<p align="center">Bot Telegram nhận đơn gỡ nội dung: khách gửi link, xem giá, thanh toán; admin nhận đơn kèm link.<br>
<a href="https://t.me/MediaRemoverHelpBot">@MediaRemoverHelpBot</a> · <a href="https://mediaremover.net">mediaremover.net</a></p>

## Chức năng

**Khách hàng**
- Dán link là bot tự nhận ra nền tảng và dạng nội dung, tính giá theo link thật.
- 16 nền tảng: Facebook, TikTok, Instagram, YouTube, Threads, X, Reddit, Blogger, WordPress.com, Substack, Discord, Telegram, Shopee, Google Maps, Google Search và website khác.
- Trả tiền bằng QR chuyển khoản (VietQR) hoặc USDT.
- Theo dõi tiến trình đơn, nhận tin khi bắt đầu và khi xong. Giao diện tiếng Việt và tiếng Anh.

**Admin**
- Nhận đơn kèm link ngay khi khách trả đủ tiền, xử lý bằng nút bấm.
- Sửa dạng khi link thuộc loại giá cao hơn, bot tự báo khách trả phần chênh. Quản lý hoàn tiền.
- Sửa giá ngay trong bot, thống kê, tìm đơn, chặn khách, gửi thông báo, tải danh sách đơn.

## Lệnh

| Khách | Việc | | Admin | Việc |
|---|---|---|---|---|
| `/start`, `/menu` | gửi link cần gỡ | | `/admin` | bảng quản trị |
| `/don`, `/orders` | đơn của tôi | | `/viec` | đơn cần làm |
| `/search` | tìm đơn | | `/gia` | bảng giá |
| `/profile` | tài khoản | | `/stats` | thống kê |
| `/help` | hướng dẫn | | `/admin_user` | xem một khách |
| `/support` | liên hệ hỗ trợ | | `/admin_block`, `/admin_unblock` | chặn, bỏ chặn |
| `/feedback` | gửi góp ý | | `/admin_broadcast` | gửi thông báo |
| `/ngonngu`, `/language` | đổi ngôn ngữ | | `/admin_export` | tải danh sách đơn |
| `/cancel` | bỏ bước đang làm | | `/admin_ping` | kiểm tra bot |

Admin gõ `#1001` để mở nhanh đơn 1001.

## Cài đặt

Cần Python 3.12.

```bash
python -m venv .venv
.venv/bin/pip install -r requirements.txt      # Windows: .venv\Scripts\pip
cp .env.example .env                           # điền BOT_TOKEN, ADMIN_IDS và nơi nhận tiền
.venv/bin/python -m mrbot                      # Windows: .\run.ps1
```

Lần đầu chạy, admin gõ `/gia` để nhập giá. Dạng chưa có giá thì khách không thấy và không đặt được.

| Biến trong `.env` | Ý nghĩa |
|---|---|
| `BOT_TOKEN` | token lấy từ @BotFather |
| `ADMIN_IDS` | ID Telegram của admin, cách nhau dấu phẩy |
| `PAYMENT_*` | tài khoản nhận chuyển khoản |
| `PAYMENT_HUB_SECRET` | khoá ký của dịch vụ báo tiền vào; để trống thì admin xác nhận bằng tay |
| `USDT_ADDRESS`, `USDT_RATE` | nhận USDT, admin xác nhận bằng tay |
| `SUPPORT`, `WEBSITE` | nút hỗ trợ và website |
| `TEST_MODE` | `true`: chỉ admin dùng được, giá mẫu, không có tiền thật, dữ liệu riêng |

Không bao giờ đưa tệp `.env` lên GitHub.

## Mã nguồn

| Tệp | Việc |
|---|---|
| `mrbot/links.py`, `opener.py` | nhận dạng link; mở link rút gọn, chỉ với tên miền cho phép |
| `mrbot/store.py` | đơn, giá, tiền vào và hàng chờ thông báo (SQLite) |
| `mrbot/payments.py` | mã chuyển khoản, QR, cổng báo tiền vào có chữ ký |
| `mrbot/bot.py`, `commands.py`, `texts.py` | màn hình, lệnh và chữ |
| `mrbot/catalog.py` | nền tảng, dạng nội dung và cách đọc giá |

## Kiểm tra

```bash
pip install -r requirements-dev.txt
ruff check . && pytest -q
```

Bộ thử chạy bot với một Telegram giả: gõ mọi lệnh, bấm mọi nút ở từng trạng thái đơn, và đối chiếu hơn 250 mẫu link.
