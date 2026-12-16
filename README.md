# Autotrade Bot (MT5 / Exness)

Bot giao dịch XAUUSD M15 với 3 indicator độc lập, giá lấy trực tiếp từ MT5. Có web chart realtime với nút bật/tắt từng indicator.

| Indicator | Vào lệnh | SL / TP | Magic |
|---|---|---|---|
| Trendlines with Breaks | B = phá đường xu hướng giảm (BUY), S = phá đường xu hướng tăng (SELL); `mode: reverse` đảo lệnh khi có tín hiệu ngược | 10 / 10 giá | 260604 |
| PO3 (HTF Power of 3) | Đường trailing xanh = BUY, đỏ = SELL; đường ngược màu thì đóng lệnh cũ, mở lệnh mới | 3×ATR14 / 2×ATR14 | 260602 |
| ATR Channel | B/S khi kênh ATR(100) đảo chiều, chỉ theo EMA800; tín hiệu ngược đóng lệnh | 3×ATR14 (tối đa 25) / không TP | 260603 |

Sau khi khớp, bot dời SL/TP để khoảng cách tính từ giá khớp thật.

## Cài đặt (Windows)
1. Cài MetaTrader 5 của Exness, đăng nhập tài khoản. Bật nút **Algo Trading** (tam giác xanh). Hiện `XAUUSDm` trong Market Watch.
2. Python 3.12:
   ```
   py -3.12 -m venv .venv
   .venv\Scripts\pip install -r requirements.txt
   ```
3. `copy .env.example .env`, điền `MT5_LOGIN`, `MT5_PASSWORD`, `MT5_SERVER`, `MT5_PATH` (đường dẫn `terminal64.exe`),
   `WEB_TOKEN` (chuỗi ngẫu nhiên dài). `DRY_RUN=true` để chỉ giả lập, `false` để vào lệnh.
4. Tham số nằm trong `config.yaml`.

## Chạy
- Nhấp đúp `run.bat`. Chỉ chạy được 1 bot một lúc (khóa `data/bot.lock`).
- Chart: `http://127.0.0.1:8000/?token=<WEB_TOKEN>`. Nút **Trendlines / PO3 / ATR Channel** ở góc trên: bật = hiển thị + vào lệnh,
  tắt = ẩn và không vào lệnh (lệnh đang mở vẫn tự chạy tới SL/TP). Trạng thái lưu ở `data/toggles.json`.
- Log: `logs/bot.log` (xoay vòng theo ngày). Lệnh: `data/trades.db` (cột `source` = trendlines / po3 / atr_channel).

## Kiểm tra
```
.venv\Scripts\python -m pytest -q
.venv\Scripts\python -m tools.test_order          # mở + đóng 1 lệnh 0.01 trên DEMO, magic riêng 260699
```

## Tài khoản thật
- `allow_real_account: false` trong `config.yaml`: bot từ chối vào lệnh trên tài khoản không phải demo cho tới khi bạn đổi thành `true`.
- Exness Standard dùng `XAUUSDm`; Pro/Raw/Zero thường là `XAUUSD` và có commission.

## Chạy 24/7 trên VPS Windows (NSSM)
MT5 phải mở và đăng nhập trong cùng user Windows, nên chạy service dưới user đó (không dùng LocalSystem):
```
nssm install AutoTrade "D:\autotrade\.venv\Scripts\python.exe" "-m bot.main"
nssm set AutoTrade AppDirectory "D:\autotrade"
nssm set AutoTrade ObjectName .\<user> <password>
nssm set AutoTrade AppExit Default Restart
nssm set AutoTrade AppRestartDelay 10000
nssm start AutoTrade
```
Cho MT5 tự mở khi đăng nhập Windows (shortcut trong `shell:startup`) và bật tự đăng nhập Windows trên VPS.
Hoặc đơn giản: Task Scheduler, trigger "At log on", action `run.bat`.

Xem UI từ xa: `ssh -L 8000:127.0.0.1:8000 user@vps` rồi mở `http://127.0.0.1:8000/?token=...`.
