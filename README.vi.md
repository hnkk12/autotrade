<div align="center">

[English](README.md) | **Tiếng Việt**

<img src="docs/banner.svg" alt="AutoTrade: Bot giao dịch vàng tự động 24/7" width="100%">

# AutoTrade: Bot giao dịch vàng tự động 24/7

**Hệ thống giao dịch XAU/USD tự động hoàn toàn: biến chiến lược TradingView thành lệnh thật có quản lý rủi ro trên MetaTrader 5.**

*Thiết kế và phát triển độc lập bởi **[Hà Nam Khang](https://www.linkedin.com/in/hnkk12/)***

<br>

<img src="https://img.shields.io/badge/Python-3.12-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python">
<img src="https://img.shields.io/badge/MetaTrader-5-0B6BCB?style=for-the-badge&logo=metatrader&logoColor=white" alt="MetaTrader 5">
<img src="https://img.shields.io/badge/FastAPI-WebSocket-009688?style=for-the-badge&logo=fastapi&logoColor=white" alt="FastAPI">
<img src="https://img.shields.io/badge/Telegram-Th%C3%B4ng%20b%C3%A1o-26A5E4?style=for-the-badge&logo=telegram&logoColor=white" alt="Telegram">

<img src="https://img.shields.io/badge/Th%E1%BB%8B%20tr%C6%B0%E1%BB%9Dng-XAU%2FUSD%20(V%C3%A0ng)-E0A92E?style=flat-square" alt="Thị trường">
<img src="https://img.shields.io/badge/Khung-M15-7D8592?style=flat-square" alt="Khung thời gian">
<img src="https://img.shields.io/badge/Chi%E1%BA%BFn%20l%C6%B0%E1%BB%A3c-3-12AF9F?style=flat-square" alt="Chiến lược">
<img src="https://img.shields.io/badge/Tests-50%20passing-2EA043?style=flat-square&logo=pytest&logoColor=white" alt="Tests">
<img src="https://img.shields.io/badge/Ch%E1%BA%A1y-24%2F7%20tr%C3%AAn%20VPS%20Windows-5B8CFF?style=flat-square&logo=windows&logoColor=white" alt="Triển khai">
<img src="https://img.shields.io/badge/Tr%E1%BA%A1ng%20th%C3%A1i-Forward%20test%20(demo)-EC3333?style=flat-square" alt="Trạng thái">

<br>

[Điểm nổi bật](#-điểm-nổi-bật) ·
[Chiến lược](#-chiến-lược) ·
[Backtest](#-kết-quả-backtest) ·
[Quản lý rủi ro](#%EF%B8%8F-quản-lý-rủi-ro) ·
[Kiến trúc](#%EF%B8%8F-kiến-trúc) ·
[Dashboard](#%EF%B8%8F-dashboard-realtime) ·
[Cài đặt](#-cài-đặt)

</div>

---

## ✨ Điểm nổi bật

<table>
<tr>
<td width="50%" valign="top">

### 📈 Chiến lược
- **Hai mô hình bổ trợ nhau**: **Power-of-3** theo phiên (phá vỡ/đảo chiều) và **ATR Channel** đi theo xu hướng
- Indicator Pine Script được port sang Python, khớp phiên với TradingView
- Chỉ quyết định trên **nến đã đóng**, nên tín hiệu không bao giờ vẽ lại

</td>
<td width="50%" valign="top">

### 🛡️ Rủi ro
- **Cắt lỗ theo biến động** (3×ATR), có mức trần
- **Giới hạn lỗ trong ngày**: chạm ngưỡng thì ngừng mở lệnh mới tới hết ngày
- **1 tín hiệu chỉ 1 lệnh**, chặn tài khoản thật, dời SL/TP theo giá khớp thật

</td>
</tr>
<tr>
<td width="50%" valign="top">

### ⚡ Vận hành
- Chạy **24/7 trên VPS Windows**, tự kết nối lại khi sàn mất kết nối
- Mỗi chiến lược có magic number, nút bật/tắt và theo dõi lời lỗ riêng
- **Thông báo Telegram** cho mọi lệnh mở, lệnh đóng và sự cố kết nối

</td>
<td width="50%" valign="top">

### 🖥️ Phân tích
- Chart realtime với điểm vào, hộp TP/SL và tín hiệu
- **Bar Replay giống TradingView**, tốc độ 0.1×–10×
- **Bảng backtest trượt** (1–12 tháng), cập nhật sau mỗi nến đóng

</td>
</tr>
</table>

---

## 🧠 Chiến lược

| | Chiến lược | Điều kiện vào lệnh | Cắt lỗ | Chốt lời | Thoát lệnh |
|:-:|---|---|:-:|:-:|---|
| 🔵 | **PO3 (HTF Power of 3)** | Mỗi phiên 2 ngày: vùng tích lũy 10 nến → **phá vỡ** = tín hiệu 1; giá cắt đường trailing 3×ATR → **đảo chiều** = tín hiệu 2 | 3×ATR14 | 2×ATR14 | TP, SL hoặc tín hiệu ngược |
| 🟢 | **ATR Channel** | Giá đóng phá kênh `hl2 ± 2.5×ATR(100)`, **chỉ vào lệnh cùng chiều EMA800** | 3×ATR14, tối đa $25 | Không có, để lệnh chạy | SL hoặc tín hiệu ngược |
| ⚪ | **Trendline Breakouts** *(tùy chọn)* | Giá đóng phá đường xu hướng dốc theo ATR, kẻ từ đỉnh/đáy đã xác nhận | $10 | $10 | TP, SL hoặc tín hiệu ngược |

> **Vì sao dùng hai mô hình?** PO3 có **tỷ lệ thắng cao với TP ngắn**, còn ATR Channel có **tỷ lệ thắng thấp nhưng lệnh thắng rất lớn**. Mỗi chiến lược giữ tối đa 1 lệnh và giao dịch độc lập với nhau.

<details>
<summary><b>🔍 Chi tiết logic phiên PO3</b></summary>

1. **Tích lũy**: cứ 2 ngày giao dịch bắt đầu một phiên mới, lúc 22:00 UTC (giờ vàng mở cửa lại). Đỉnh/đáy của 10 nến đầu tạo thành vùng tích lũy.
2. **Thao túng**: nến đầu tiên đóng ngoài vùng sẽ mở lệnh theo hướng phá vỡ và bắt đầu đường trailing 3×ATR.
3. **Phân phối**: giá đóng cắt qua đường trailing thì đảo lệnh và bắt đầu đường mới theo chiều ngược lại.
4. Cắt đường lần thứ hai thì kết thúc phiên. Mỗi phiên có **tối đa 2 tín hiệu**.

</details>

<details>
<summary><b>🔍 Chi tiết bộ lọc ATR Channel</b></summary>

- Tín hiệu đảo kênh ngược chiều EMA800 chỉ **đóng** lệnh ngược chiều, **không mở** lệnh mới. Nhờ vậy bot đứng ngoài khi giá chạy ngược xu hướng lớn.
- Vì không có TP cố định, phần lớn lợi nhuận đến từ vài tháng có xu hướng mạnh. Đây là đặc trưng bình thường của chiến lược theo xu hướng với tỷ lệ thắng khoảng 35%.

</details>

---

## 📊 Kết quả backtest

Lệnh mô phỏng trên dữ liệu Exness XAUUSDm M15, chụp giữa tháng 10/2026. Đơn vị là **giá, bằng USD ở lot 0.01**. Đã tính spread, và nếu SL lẫn TP cùng nằm trong một nến thì tính là chạm SL.

<table>
<tr>
<th align="center">Giai đoạn</th>
<th align="center" colspan="3">🔵 PO3</th>
<th align="center" colspan="3">🟢 ATR Channel</th>
</tr>
<tr>
<td></td>
<td align="center"><i>Lệnh</i></td><td align="center"><i>Tỷ lệ thắng</i></td><td align="center"><i>Lời/lỗ</i></td>
<td align="center"><i>Lệnh</i></td><td align="center"><i>Tỷ lệ thắng</i></td><td align="center"><i>Lời/lỗ</i></td>
</tr>
<tr><td>1 tháng</td><td align="center">22</td><td align="center">59.1%</td><td align="right">+21.5</td><td align="center">19</td><td align="center">36.8%</td><td align="right">+10.4</td></tr>
<tr><td>3 tháng</td><td align="center">66</td><td align="center">59.1%</td><td align="right">+29.1</td><td align="center">58</td><td align="center">34.5%</td><td align="right">+297.6</td></tr>
<tr><td>6 tháng</td><td align="center">131</td><td align="center">60.3%</td><td align="right">+52.9</td><td align="center">115</td><td align="center">35.7%</td><td align="right">+347.8</td></tr>
<tr><td><b>12 tháng</b></td><td align="center"><b>260</b></td><td align="center"><b>60.4%</b></td><td align="right"><b>+335.5</b></td><td align="center"><b>232</b></td><td align="center"><b>31.5%</b></td><td align="right"><b>+1,220.4</b></td></tr>
</table>

<div align="center">

| 💰 Danh mục 12 tháng | 📉 Sụt giảm tối đa | 🎯 Tổng số lệnh |
|:-:|:-:|:-:|
| **+$1,556 mỗi 0.01 lot** | **≈ $342 mỗi 0.01 lot** | **492** |

</div>

> **Điểm đáng chú ý:** ATR Channel tạo ra **khoảng 78% lợi nhuận dù chỉ thắng 31.5%**. Kỳ vọng dương đến từ tỷ lệ lời/lỗ bất đối xứng, không phải từ việc đoán đúng nhiều.

> ⚠️ Kết quả backtest là giả định, chưa tính trượt giá và phí qua đêm. Hệ thống hiện đang **forward-test trên tài khoản demo**.

---

## 🛡️ Quản lý rủi ro

| Cơ chế | Cách hoạt động |
|---|---|
| 🎯 **Cắt lỗ theo biến động** | SL = 3×ATR14 tính từ nến tín hiệu, tối đa $25 (ATR Channel) |
| 🛑 **Giới hạn lỗ ngày** | ATR Channel ngừng mở lệnh khi đã lỗ $50 trong ngày (UTC) |
| 1️⃣ **1 tín hiệu chỉ 1 lệnh** | Chặn bằng database, khởi động lại hay mất kết nối cũng không mở trùng |
| 🔁 **1 lệnh mỗi chiến lược** | Tín hiệu cùng chiều thì giữ lệnh; ngược chiều thì đảo, và không đảo nếu đóng lệnh cũ thất bại |
| ⏱️ **Bỏ tín hiệu cũ** | Tín hiệu quá 120 giây (do kết nối lại hoặc thị trường nghỉ) bị bỏ qua |
| 📐 **Căn theo giá khớp** | Dời SL/TP để khoảng cách tính đúng từ giá khớp thật |
| 🔒 **Chặn tài khoản thật** | Từ chối tài khoản thật trừ khi bật `allow_real_account: true`; khóa chỉ cho chạy 1 bot một lúc |

---

## 🏗️ Kiến trúc

```mermaid
flowchart LR
    MT5[("🏦 MetaTrader 5<br/>Exness XAUUSDm")] -->|giá & nến M15| ENG

    subgraph BOT["🤖 AutoTrade bot (Python)"]
        ENG["⚙️ Engine<br/>xử lý nến đóng"] --> IND["📈 Indicator<br/>PO3 · ATR Channel · Trendlines"]
        IND -->|tín hiệu| RISK["🛡️ Bộ lọc rủi ro<br/>bật/tắt · tuổi tín hiệu · lỗ ngày · chống trùng"]
        RISK --> EXE["🎯 Executor<br/>đặt lệnh · SL/TP · đảo lệnh"]
        EXE --> DB[("🗄️ SQLite<br/>nhật ký lệnh")]
    end

    EXE -->|lệnh| MT5
    EXE -->|thông báo| TG["✈️ Telegram"]
    ENG -->|WebSocket| WEB["🖥️ Web dashboard<br/>chart · replay · backtest"]

    style BOT fill:#131c2b,stroke:#e0a92e,color:#e6e9ef
    style MT5 fill:#0b6bcb,stroke:#0b6bcb,color:#fff
    style TG fill:#26a5e4,stroke:#26a5e4,color:#fff
    style WEB fill:#12af9f,stroke:#12af9f,color:#fff
```

---

## 🖥️ Dashboard realtime

- 🕯️ **Chart nến realtime** (TradingView Lightweight Charts) có đường chiến lược, mũi tên B/S và hộp TP/SL cho cả lệnh thật lẫn lệnh mô phỏng
- 🔘 **Bật/tắt chiến lược bằng một nút**: chiến lược bị tắt sẽ ẩn khỏi chart và ngừng giao dịch
- ⏪ **Bar Replay**: chọn nến, ngày hoặc điểm ngẫu nhiên, chạy ở 0.1×–10×, tua từng nến (`Shift+→`) hoặc quay về realtime
- 📊 **Bảng backtest**: bảng thu gọn 1/2/3/4/5/6 tháng và 1 năm cho từng chiến lược; khi Replay thì tính từ 0 tại nến bắt đầu
- 📋 Số dư, equity, lời/lỗ trong ngày, lệnh đang mở và lịch sử lệnh có nhãn theo chiến lược

---

## 🚀 Cài đặt

<details>
<summary><b>Cài trên Windows (bấm để mở)</b></summary>

**1. MetaTrader 5**: cài MT5 của Exness, đăng nhập, bật nút **Algo Trading** và hiện `XAUUSDm` trong Market Watch.

**2. Python 3.12**
```bash
py -3.12 -m venv .venv
.venv\Scripts\pip install -r requirements.txt
```

**3. Thông tin bí mật**: `copy .env.example .env`, rồi điền `MT5_LOGIN`, `MT5_PASSWORD`, `MT5_SERVER`, `WEB_TOKEN`, và nếu cần thì token bot Telegram cùng chat ID. Để `DRY_RUN=true` nếu chỉ muốn giả lập, không gửi lệnh.

**4. Chạy**: nhấp đúp `run.bat` rồi mở `http://127.0.0.1:8000/?token=<WEB_TOKEN>`.

**5. Tham số chiến lược** nằm trong `config.yaml`.

</details>

<details>
<summary><b>Chạy 24/7 trên VPS</b></summary>

- Bật tự đăng nhập Windows, đặt shortcut MT5 và `run.bat` vào `shell:startup` để bot tự chạy lại khi VPS khởi động lại.
- Chỉ chạy được 1 bot một lúc (khóa `data/bot.lock`).
- Xem web từ xa qua SSH tunnel: `ssh -L 8000:127.0.0.1:8000 user@vps`.

</details>

<details>
<summary><b>Kiểm thử</b></summary>

```bash
.venv\Scripts\python -m pytest -q
```
50 unit test kiểm tra indicator (phiên PO3, ATR Channel, đỉnh/đáy trendline), cách tính SL/TP và định dạng tin Telegram.

</details>

<details>
<summary><b>Cấu trúc thư mục</b></summary>

```
bot/
├── engine.py        # vòng xử lý nến đóng, luồng tín hiệu → lệnh
├── po3.py           # phiên Power-of-3 + mô phỏng lệnh
├── atr_channel.py   # kênh ATR + bộ lọc EMA
├── trendlines.py    # phá vỡ trendline từ đỉnh/đáy
├── executor.py      # gửi lệnh, SL/TP, đảo lệnh, căn theo giá khớp
├── mt5_client.py    # kết nối MetaTrader 5, tự kết nối lại
├── api.py           # backend dashboard FastAPI + WebSocket
└── notify.py        # thông báo Telegram
static/              # web dashboard (chart, replay, bảng backtest)
tests/               # bộ test pytest
```

</details>

---

## ⚠️ Lưu ý

Dự án chỉ phục vụ nghiên cứu và học tập, **không phải lời khuyên đầu tư**. Giao dịch sản phẩm đòn bẩy như CFD vàng có rủi ro thua lỗ cao. Kết quả quá khứ hay mô phỏng không đảm bảo kết quả trong tương lai.

---

<div align="center">

### 👤 Tác giả

**Hà Nam Khang**: người thiết kế và phát triển độc lập dự án này

[![LinkedIn](https://img.shields.io/badge/LinkedIn-hnkk12-0A66C2?style=for-the-badge&logo=linkedin&logoColor=white)](https://www.linkedin.com/in/hnkk12/)
[![GitHub](https://img.shields.io/badge/GitHub-hnkk12-181717?style=for-the-badge&logo=github&logoColor=white)](https://github.com/hnkk12)
[![HKFin AI](https://img.shields.io/badge/HKFin%20AI-hkfinai.com-E0A92E?style=for-the-badge)](https://hkfinai.com)

<sub>© 2026 Hà Nam Khang. Bảo lưu mọi quyền.</sub>

</div>
