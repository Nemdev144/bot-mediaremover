<p align="center"><img src="assets/avatar.jpg" width="120" alt="MediaRemover"></p>
<h1 align="center">MediaRemover Bot</h1>
<p align="center">Bot Telegram nhận đơn gỡ nội dung: khách gửi link, admin gửi giá cố định, khách đồng ý thì trả tiền; admin làm rồi báo kết quả.<br>
<a href="https://t.me/MediaRemoverHelpBot">@MediaRemoverHelpBot</a> · <a href="https://mediaremover.net">mediaremover.net</a></p>

## Chức năng

**Khách hàng**
- Dán một hoặc nhiều link, mỗi link là một đơn có giá riêng. Bot tự nhận ra nền tảng và dạng nội dung.
- Giá cố định, không trả giá: đồng ý thì trả tiền, không thì bấm “Không làm”.
- Có thắc mắc thì bấm “Nhắn admin” để mở thẳng Telegram của admin, câu nhắn có sẵn số đơn. Bot không chuyển lời qua lại.
- 16 nền tảng: Facebook, TikTok, Instagram, YouTube, Threads, X, Reddit, Blogger, WordPress.com, Substack, Discord, Telegram, Shopee, Google Maps, Google Search và website khác.
- Khách cũ vào lại thấy ngay đơn đang mở.
- Trả tiền bằng QR chuyển khoản (VietQR), Telegram Stars hoặc USDT.
- Theo dõi tiến trình đơn có giờ từng mốc, nhận tin khi bắt đầu và khi xong.
- Xác nhận đã gỡ xong hoặc báo vẫn còn thấy, rồi chấm sao.
- Thấy rõ bảo hành và cam kết hoàn tiền trước khi trả; còn hạn bảo hành thì báo lại ngay trong đơn.
- Được nhắc một lần nếu đã có giá mà chưa trả tiền, tắt được. Đủ 7 ngôn ngữ như website: Việt, Anh, Trung, Nhật, Pháp, Ả Rập, Khmer; khách mới chọn khi bấm /start.

**Admin**
- Bốn bước: nhận link, báo giá, làm, hoàn thành hoặc không làm được. Mỗi đơn chỉ có một thẻ mới nhất trong khung chat.
- Báo giá bằng giá gợi ý hoặc gõ giá, thời gian và bảo hành trong một dòng.
- Được nhắc khi khách chờ báo giá quá 15 phút, cả ngày lẫn đêm.
- Khách trả đủ tiền thì admin bấm xác nhận, đơn mới chuyển sang đang làm. Quá 30 phút chưa xác nhận thì bot nhắc.
- Gửi tin cho khách bằng nút hoặc trả lời thẳng vào thẻ đơn.
- Khách không dùng tiếng Việt xem giá bằng USD theo `USDT_RATE` lúc báo giá, khách Việt xem bằng đồng; admin gõ `200$` hay `5tr2` đều được, sổ sách luôn là đồng.
- Thống kê theo hôm nay, 7 ngày, tháng này hoặc tất cả: link nhận, đã chốt, hoàn thành, không làm được, tiền vào và đã hoàn.
- Hoàn tiền: khách nhắn thẳng admin bằng nút có sẵn số đơn, bot không hỏi và không lưu số tài khoản. Đơn trả bằng sao thì bot trả sao thẳng về tài khoản khách.
- Tiền vào không rõ của ai thì gắn được vào đúng đơn; khách trả dư thì có nhắc trả lại.
- Sửa giá gợi ý ngay trong bot, tìm đơn, chặn khách, gửi thông báo.

## Lệnh

| Khách | Việc | | Admin | Việc |
|---|---|---|---|---|
| `/start`, `/menu` | gửi link cần gỡ | | `/admin` | bảng quản trị |
| `/don`, `/orders` | đơn của tôi | | `/viec` | đơn đang làm |
| `/huongdan`, `/guide`, `/help` | cách dùng | | `/gia` | giá gợi ý |
| `/lienhe`, `/contact`, `/support` | nhắn admin | | `/stats` | thống kê |
| `/search` | tìm đơn theo số hoặc link | | `/admin_user` | xem một khách |
| `/profile` | tài khoản | | `/admin_block`, `/admin_unblock` | chặn, bỏ chặn |
| `/feedback` | gửi góp ý | | `/admin_broadcast` | gửi thông báo |
| `/ngonngu`, `/language` | đổi ngôn ngữ | | `/admin_ping` | kiểm tra bot |
| `/huy`, `/cancel` | chỉ cách huỷ đơn; với admin là bỏ bước đang gõ | | `/baogia` | đơn chờ báo giá, chờ khách đồng ý |
| `/chinhsach`, `/policy` | hoàn tiền, bảo hành, dữ liệu | | | |

Gõ `1001` hoặc `#1001` để mở nhanh đơn 1001. Khách chỉ mở được đơn của mình.

## Cài đặt

Cần Python 3.12.

```bash
python -m venv .venv
.venv/bin/pip install -r requirements.txt      # Windows: .venv\Scripts\pip
cp .env.example .env                           # điền BOT_TOKEN, ADMIN_IDS và nơi nhận tiền
.venv/bin/python -m mrbot                      # Windows: .\run.ps1
```

Admin gõ `/gia` để nhập giá gợi ý (không bắt buộc). Khách không thấy bảng này.
Ví dụ: `1.500.000, 1-3 ngày, BH 30 ngày` (`BH vĩnh viễn` cũng được, bỏ trống là không bảo hành).

Link và tin nhắn của đơn đã đóng tự xoá sau 14 ngày, tính từ khi đơn đóng hoặc hết bảo hành; bot chỉ giữ số tiền để thống kê.

| Biến trong `.env` | Ý nghĩa |
|---|---|
| `BOT_TOKEN` | token lấy từ @BotFather |
| `ADMIN_IDS` | ID Telegram của admin, cách nhau dấu phẩy |
| `PAYMENT_*` | tài khoản nhận chuyển khoản |
| `PAYMENT_HUB_SECRET` | khoá ký của dịch vụ báo tiền vào; để trống thì admin xác nhận bằng tay |
| `PAYPAL_PAYMENTS`, `PAYMENT_HUB_URL` | nhận PayPal: `off`, `admin` (chỉ admin thấy, để thử), `live`; và nơi xin trang trả tiền |
| `USDT_ADDRESS`, `USDT_RATE` | nhận USDT, admin xác nhận bằng tay |
| `STARS_RATE` | số đồng cho 1 sao Telegram, mặc định 338; `0` là không nhận sao |
| `SUPPORT`, `WEBSITE` | tài khoản admin (`@ten`) để khách nhắn khi cần hỗ trợ hoặc hoàn tiền, và website |
| `TEST_MODE` | `true`: chỉ admin dùng được, giá mẫu, không có tiền thật, dữ liệu riêng |

Không bao giờ đưa tệp `.env` lên GitHub.

## Mã nguồn

| Tệp | Việc |
|---|---|
| `mrbot/links.py`, `opener.py` | nhận dạng link; mở link rút gọn, chỉ với tên miền cho phép |
| `mrbot/store.py` | đơn, giá, tiền vào và hàng chờ thông báo (SQLite) |
| `mrbot/paypal.py` | trang trả tiền PayPal của một đơn |
| `mrbot/payments.py` | mã chuyển khoản, QR, cổng báo tiền vào có chữ ký |
| `mrbot/bot.py`, `commands.py`, `texts.py`, `lang/` | màn hình, lệnh và chữ; mỗi tệp trong `lang/` là một thứ tiếng |
| `mrbot/deal.py` | nhận link, báo giá |
| `mrbot/stars.py` | hoá đơn và hoàn trả Telegram Stars |
| `mrbot/care.py` | gửi tin, báo xong, đánh giá, nhắc thanh toán |
| `mrbot/catalog.py` | nền tảng, dạng nội dung và cách đọc giá |

## Web admin

Đặt `WEB_SECRET` (từ 32 ký tự), `WEB_LISTEN` và `WEB_URL` thì bot mở một API nội bộ cho web admin: xem số liệu, đơn, khách, giá gợi ý, nhật ký và làm mọi việc như nút trong Telegram. API chỉ nghe trong máy (tệp socket hoặc 127.0.0.1), mỗi yêu cầu có chữ ký HMAC và chỉ dùng được một lần. Admin gõ `/login` để lấy link đăng nhập dùng một lần, hết hạn sau 5 phút. Để trống `WEB_SECRET` là tắt.

## Kiểm tra

```bash
pip install -r requirements-dev.txt
ruff check . && pytest -q
```

Bộ thử chạy bot với một Telegram giả: gõ mọi lệnh, bấm mọi nút ở từng trạng thái đơn, và đối chiếu hơn 250 mẫu link.

## Chạy trên máy chủ

Thư mục `deploy/` có dịch vụ systemd (`mrbot.service`, tài khoản riêng, giới hạn RAM) và sao lưu hằng ngày (`mrbot-backup.timer`, giữ 7 bản).

Lấy lại dữ liệu từ một bản sao lưu:

```bash
systemctl stop mrbot
cd /var/lib/mrbot
mv data/bot.db data/bot.db.hong; rm -f data/bot.db-wal data/bot.db-shm
cp backup/bot-NGAY-GIO.db data/bot.db
chown mrbot:mrbot data/bot.db
systemctl start mrbot
```
Mã nằm ở `/opt/mrbot/current`, dữ liệu ở `/var/lib/mrbot`, cấu hình ở `/etc/mrbot/env`. Mỗi token chỉ chạy được ở một nơi.

`deploy/watch.py` (`mrbot-watch.timer`) chạy riêng với bot: mỗi phút hỏi `/health`, nhắn Telegram cho admin khi bot ngừng quá 3 phút, chạy lại, hoặc gặp lỗi.
