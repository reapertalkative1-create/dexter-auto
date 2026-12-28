# Chuyển tiếp một bài viết kênh vào nhóm đã tham gia

Ngày: 2026-12-22
Trạng thái: đã triển khai
Ghi chú: hành vi chuyển tiếp, bỏ qua nhóm từ chối và Dừng/Bắt đầu đã được thay
bằng bản thiết kế `2026-12-28-forward-true-forward-design.md`.

## Mục tiêu

Trang **FORWARD** trong web cho phép chọn **một** tài khoản Telegram đang lưu, dán
**một link bài viết** dạng `t.me/<kênh>/<số>` (kèm lời nhắn tuỳ chọn), dán **danh
sách link nhóm**, rồi để DEXTER gửi link bài đó vào từng nhóm theo thứ tự ngẫu
nhiên, mỗi lần cách nhau ngẫu nhiên 150–180 giây.

## Phạm vi

- Trong web (trang FORWARD nhúng bảng điều khiển DEXTER trong iframe), không phải
  ứng dụng riêng.
- Một tài khoản cho cả lượt: cần tệp `.session`, có API ID/Hash, không ở trạng
  thái `reauth` và không mang health `revoked`/`banned`/`deleted`/`missing`.
- Lượt chạy sao chép tệp phiên sang thư mục tạm rồi mở client trên bản sao; tệp
  phiên gốc không bị ghi. Không tự xoá tài khoản, không tự đăng nhập lại.
- Gửi đúng **link bài viết** (Telegram tự hiện preview), thêm lời nhắn nếu người
  dùng nhập: nội dung là `lời nhắn\nlink`, không có lời nhắn thì chỉ link. Không
  tải nội dung bài gốc về máy.
- Danh sách nhóm do người dùng dán, mỗi dòng một link (dấu phẩy cũng được coi là
  xuống dòng), tối đa 200 nhóm; trùng khoá nhóm thì chỉ giữ một dòng.
- Không tự vào nhóm ngoài các link mời mà người dùng dán; không mời thành viên,
  không chạy nhiều tài khoản cùng lúc.

## Dạng link

### Link bài viết

Nhận `https://t.me/<kênh>/<số>`, `t.me/...`, `telegram.me/...`, `telegram.dog/...`,
có thể kèm `?single`, dấu `/` cuối hoặc dạng `/s/<kênh>/<số>`; tên kênh 4–32 ký tự
bắt đầu bằng chữ cái, số bài là chữ số (tối đa 12 chữ số). Chuẩn hoá thành
`https://t.me/<kênh>/<số>`. Không nhận link kênh trần (`https://t.me/kenh`),
`@kenh` hay link không phải bài viết.

### Link nhóm

| Dạng được nhận | Khoá nhóm |
| --- | --- |
| `t.me/<tên>`, `t.me/<tên>/<bài>`, `t.me/<tên>/<topic>/<bài>` | `username:<tên chữ thường>` |
| `t.me/s/<tên>`, `@<tên>`, `tg://resolve?domain=<tên>` | `username:<tên chữ thường>` |
| `t.me/c/<số>` (kèm bài/topic cũng được) | `id:<số>` |
| `t.me/+<mã>`, `t.me/joinchat/<mã>`, `tg://join?invite=<mã>` | `invite:<mã giữ nguyên hoa thường>` |

- Link web nhận `http://`/`https://` hoặc không có scheme, có thể có `www.`, dấu
  `/` cuối, `?query`, `#fragment`; host chỉ nhận `t.me`, `telegram.me`,
  `telegram.dog`.
- Tên nhóm 4–32 ký tự `[A-Za-z][A-Za-z0-9_]{3,31}`; mã mời 8–64 ký tự
  `[A-Za-z0-9_-]`.
- Bị từ chối: các đường dẫn không phải chat (`addstickers`, `share`, `proxy`,
  `socks`, `login`, `setlanguage`, `confirmphone`, `invoice`, `contact`), tên toàn
  số, scheme khác `http(s)` (ví dụ `ftp://`), `t.me/+` rỗng, hash mời quá ngắn,
  `t.me/c/<không phải số>`, chữ không có dạng link nhóm.

### Cách mở nhóm lúc gửi

- `username:<tên>`: `client.get_entity(tên)` (nhóm công khai, kể cả nhóm tài khoản
  chưa tham gia — Telegram sẽ từ chối lúc gửi và nhóm bị bỏ qua).
- `id:<số>`: `t.me/c/<số>` không có username và access hash, nên tìm trong danh
  sách chat tài khoản đã tham gia (`client.iter_dialogs()`); không thấy thì bỏ qua
  với lý do "Không tìm thấy nhóm trong danh sách đã tham gia.".
- `invite:<mã>`: không phải entity. Gọi `CheckChatInviteRequest(mã)`; nếu Telegram
  trả về chat (tài khoản đã ở trong nhóm) thì gửi luôn; nếu chưa ở trong nhóm thì
  thử `JoinChannelRequest` một lần. Hết hạn, không hợp lệ, đang chờ duyệt hoặc
  không lấy được chat thì bỏ qua nhóm với lý do tương ứng.

## Kiểm tra danh sách

Nút **Kiểm tra danh sách** chỉ kiểm tra **hình dạng link** tại máy: không mở
Telegram, không mở chat, không kiểm tra tài khoản đã tham gia hay chưa.

- Dòng sai bị loại, hiện trong mục "dòng không dùng được" với lý do "Link không
  phải nhóm Telegram.".
- Các nhóm hợp lệ được lưu thành hàng đợi của một vòng mới (thay hàng đợi cũ) và
  lưu tài khoản, link bài viết, lời nhắn.
- Vì không mở chat, nhóm không tồn tại/chưa tham gia/bị chặn quyền chỉ lộ ra lúc
  gửi: nhóm đó bị bỏ qua, ghi lý do, các nhóm khác vẫn gửi tiếp.
- Không có link hợp lệ nào thì báo "Chưa có link nhóm nào hợp lệ." và không lưu.

## Nhịp gửi và vòng

- Mỗi lượt xáo trộn ngẫu nhiên các nhóm còn `pending`.
- Khoảng cách giữa hai lần gửi là ngẫu nhiên trong khoảng 150–180 giây, đo từ lúc
  gửi xong nhóm trước tới lúc bắt đầu gửi nhóm kế tiếp — kể cả khi chuyển sang
  vòng mới.
- Gửi bằng `send_message(entity, nội_dung, link_preview=True)`, mỗi lời gọi
  Telegram giới hạn 25 giây.
- Hết danh sách (không còn nhóm `pending`): xoá sạch hàng đợi của vòng đó, dựng
  vòng mới từ đúng danh sách nhóm (tất cả `pending`, tăng số vòng), xáo lại và
  chạy tiếp cho tới khi người dùng bấm Dừng.
- Nút Dừng có hiệu lực trong vòng một giây, kể cả khi đang chờ 150–180 giây; hàng
  đợi được giữ lại.

## Lưu tiến độ (tạm)

Bảng `forward_group` trong SQLite của backend:

```
forward_group(round, key, link, title, state, note, at, PRIMARY KEY(round, key))
```

- `state` là `pending`, `sent` hoặc `skipped`; `note` là lý do ngắn khi bỏ qua;
  `at` là thời điểm cập nhật.
- Các khoá trong bảng `settings`: `forward_slot`, `forward_link`, `forward_text`,
  `forward_round`.
- `phase`, `running`, `next_in`, `reason` chỉ nằm trong bộ nhớ. Khi mở lại
  DEXTER, trạng thái trả về là `ready` nếu đã có link đã lưu, `idle` nếu chưa.
- **Chạy tiếp** (`continue`) chỉ đi tiếp các nhóm còn `pending`, bỏ qua danh sách
  người dùng đang gõ trong ô, không bao giờ gửi lại nhóm đã `sent`/`skipped`
  trong cùng vòng.
- **Bắt đầu lại** (`restart`) không kèm danh sách mới: dựng vòng mới từ cùng danh
  sách (mọi nhóm về `pending`). Kèm danh sách mới: kiểm tra và thay hàng đợi như
  **Kiểm tra danh sách**.
- **Bắt đầu** (`start`) kèm danh sách: kiểm tra và thay hàng đợi rồi chạy. Không
  kèm danh sách: chạy hàng đợi đã lưu (cần đã có link bài viết).
- **Xoá danh sách** (`clear`): dừng lượt nếu đang chạy, xoá toàn bộ dòng
  `forward_group` và các khoá `forward_*` trong `settings`.
- Xong một vòng: hàng đợi cũ bị xoá và thay bằng vòng mới, nên không có dữ liệu
  tồn đọng sau khi dừng hẳn.

## Proxy

Mọi lần mở client của lượt chuyển tiếp dùng `proxy_for_run(slot)` như các thao
tác khác, nên lựa chọn "Proxy (nếu có)" / "Mạng nhà" (`PROXY_MODES = ("shared",
"direct")`, mặc định `shared`) áp dụng cho cả lượt. Ô chọn tài khoản trong trang
FORWARD hiện rõ `Proxy <kind>://host:port` hoặc `Mạng nhà` của từng tài khoản.

## Lỗi và dừng

| Tình huống | Hành vi |
| --- | --- |
| `FloodWaitError` | Dừng lượt, lý do "Telegram yêu cầu đợi N giây.", giữ hàng đợi để chạy tiếp |
| `UserBannedInChannel` | Dừng lượt, đánh dấu tài khoản health `blocked` ("Bị chặn gửi tin trong nhóm.") |
| Phiên bị thu hồi (`AuthKeyUnregistered`, `SessionRevoked`, `Unauthorized`) | Dừng lượt, tài khoản chuyển `reauth`, lý do "Phiên đã bị thu hồi. Đăng nhập lại tài khoản này." |
| `ChatWriteForbidden` | Bỏ qua nhóm, ghi "Không có quyền gửi tin trong nhóm." |
| `ChatAdminRequired` | Bỏ qua nhóm, ghi "Cần quyền quản trị để gửi." |
| `ChannelPrivate` | Bỏ qua nhóm, ghi "Nhóm riêng tư hoặc đã rời nhóm." |
| `UserNotParticipant` | Bỏ qua nhóm, ghi "Tài khoản chưa tham gia nhóm." |
| `UsernameNotOccupied`, không tìm thấy entity | Bỏ qua nhóm, ghi "Không tìm thấy nhóm theo link này." |
| `ChannelInvalid` | Bỏ qua nhóm, ghi "Link nhóm không hợp lệ." |
| `ChatForbidden` | Bỏ qua nhóm, ghi "Không truy cập được nhóm." |
| Link mời hết hạn / sai / chờ duyệt | Bỏ qua nhóm, ghi lý do tương ứng |
| Lỗi mạng (`OSError`, `asyncio.TimeoutError`, `errors.TimedOutError`, `errors.ServerError`) | Chờ 30 giây (dừng được ngay nếu bấm Dừng), thử lại đúng một lần; vẫn lỗi thì bỏ qua nhóm, ghi "Mất kết nối tới Telegram." / "Hết thời gian chờ Telegram." và chạy tiếp |
| Lỗi khác trên một nhóm | Bỏ qua nhóm, ghi `TênLỗi: mô tả` (tối đa 120 ký tự), chạy tiếp |

- Bỏ qua nhóm nghĩa là đánh dấu `skipped` kèm `note`; các nhóm khác trong vòng
  vẫn gửi bình thường.
- Đứt kết nối khi đang mở client hoặc lỗi ngoài dự kiến khác: dừng lượt, giữ
  hàng đợi, ghi `TênLỗi: mô tả` vào lý do.
- `gap` và `retry_wait` là tham số ẩn chỉ dùng cho kiểm thử (truyền vào
  `POST /forward` khi `start`/`continue`/`restart`); giao diện không bao giờ gửi
  chúng, nên lượt thật luôn dùng 150–180 giây và chờ thử lại 30 giây.

## Giao diện

- Trang FORWARD của Worker nhúng bảng điều khiển như trang Quản lý Session:
  `panelPage()` giữ `#desktopPanel` hiện với `view === "forward"`, gửi
  `{kind:"dexter-view", view:"forward"}` vào iframe, tiêu đề "Chuyển tiếp bài
  viết", mô tả "Gửi một link bài viết kênh vào các nhóm đã tham gia.". Phần
  `data-page="forward"` của Worker để trống; bản nháp chia sẻ cũ đã xoá.
- Panel (`login/control/DEXTER-SESSION.html`) có `#forwardPage` rộng hết khung
  (giống năm trang kia), chỉ hiện khi `html[data-view=forward]`; tự ẩn phần tổng
  quan tài khoản, cài đặt và chân trang.
- Bốn khối:
  1. **Tài khoản gửi** — ô chọn một tài khoản dùng được, nhãn gồm tên/alias,
     `@username`, `#slot`, `Proxy <nhãn>` hoặc `Mạng nhà`. Ghi chú số tài khoản
     dùng được. Khoá khi đang chạy.
  2. **Bài viết** — ô link bài viết + ô lời nhắn (tối đa 1024 ký tự, có bộ đếm
     `n / 1024`). Khôi phục link/lời nhắn đã lưu một lần; nhịp cập nhật không ghi
     đè nội dung đang gõ.
  3. **Nhóm nhận** — vùng dán nhiều dòng, đếm số dòng, nút **Kiểm tra danh sách**
     và ghi chú "N nhóm hợp lệ, M dòng bỏ qua."; danh sách dòng sai (link + lý do)
     trong mục gập.
  4. **Tiến độ** — chip trạng thái (Chưa có danh sách / Đang gửi / Xong vòng /
     Tạm dừng / Sẵn sàng), bộ đếm `đã gửi/tổng · bỏ qua`, dòng trạng thái
     "Đang gửi X/Y · nhóm kế tiếp sau m:ss", dòng lỗi màu đỏ, các nút hành động
     và bảng nhóm (Chờ gửi / Đã gửi / Bỏ qua + lý do).
- Nút chính đổi theo ngữ cảnh: **Bắt đầu** (chưa có hàng đợi hoặc đã sửa form) /
  **Chạy tiếp** (hàng đợi đang tạm dừng hoặc đã gửi dở, không sửa form) /
  **Bắt đầu lại** (vòng đã xong). Khi đang chạy hiện **Dừng**. Nút **Bắt đầu
  lại** (chạy lại từ đầu danh sách) và **Xoá danh sách** hiện khi có hàng đợi;
  cả hai hỏi xác nhận. Sửa form khi đang có hàng đợi mà không dán lại danh sách
  thì báo cần dán lại link nhóm trước khi chạy.
- Panel đọc `data.forward` trong `/accounts` mỗi 1,5 giây để cập nhật tiến độ và
  đếm ngược; lỗi từ backend (HTTP 409 `{"error": ...}`) hiện ở dòng đỏ.

## HTTP và dữ liệu

`POST /forward` với `{"do": ...}`:

| `do` | Dữ liệu gửi | Kết quả |
| --- | --- | --- |
| `check` | `slot`, `link`, `groups`, `text` (tuỳ chọn) | `items`, `valid`, `invalid`, `link`, `text`, `status` |
| `start` | `slot`, `link`, `groups`, `text` (tuỳ chọn); `gap`/`retry_wait` chỉ khi test | `running: true`, `total`, `round`, `status` |
| `continue` | không (bỏ qua `groups`) | `running: true`, `total`, `round`, `status` |
| `restart` | `groups` (tuỳ chọn) + `slot`/`link`/`text` | `running: true`, `total`, `round`, `status` |
| `stop` | — | `running: false`, `status` |
| `clear` | — | `status` sau khi xoá |
| `status` | — | `status` |

- Mọi lỗi kiểm tra được trả về HTTP 409 kèm `{"error": "<câu tiếng Việt>"}`.
- `forward_status()` trả `phase`, `running`, `slot`, `link`, `text`, `round`,
  `done`, `pending`, `total`, `next_in`, `reason`, `items`, `saved`.
- `saved` là danh sách tài khoản dùng được: `slot`, `name`, `alias`, `username`,
  `proxy` (nhãn proxy đang gán, rỗng nếu không có).
- Snapshot `/accounts` mang theo `forward`.

## Kiểm thử

- Backend (`tests/test_local.py`, fake client `ForwardFake`): chuẩn hoá link
  (`test_forward_links_are_normalised`), lưu hàng đợi và route
  (`test_forward_queue_and_route`), dừng rồi chạy tiếp không gửi lại
  (`test_forward_pause_then_continue_never_resends`), bỏ qua nhóm lỗi và vẫn gửi
  nhóm khác (`test_forward_bad_group_is_skipped_others_still_send`), link
  `t.me/c/<id>` tìm trong chat đã tham gia
  (`test_forward_private_id_link_finds_joined_group`), link mời hết hạn bị bỏ qua
  còn link mời hợp lệ vẫn gửi
  (`test_forward_invite_links_expired_skipped_valid_sent`), phiên bị thu hồi dừng
  lượt và chạy tiếp chỉ gửi phần còn lại
  (`test_forward_revoked_session_halts_and_continue_resumes`), lỗi mạng thử lại
  một lần rồi bỏ qua (`test_forward_network_error_retries_once`), hết vòng dựng
  vòng mới và chạy tiếp (`test_forward_round_end_rebuilds_and_continues`), dừng
  cắt ngay lúc chờ dài (`test_forward_stop_ends_long_wait_at_once`).
- Giao diện: `tests/web_actions.mjs` kiểm bốn khối, ô chọn tài khoản, kiểm tra
  danh sách; `tests/check_layout.py` kiểm trang FORWARD rộng hết khung; 
  `cloudflare/worker.test.mjs` kiểm Worker nhúng panel và không còn bản nháp cũ.

## Giới hạn đã biết

- Tài khoản `reauth` hoặc có health `revoked`/`banned`/`deleted`/`missing` bị ẩn
  khỏi ô chọn cho tới khi đăng nhập lại (trong kho dữ liệu thật có 95 tài khoản
  `reauth` như vậy).
- Các lỗi Telegram (FloodWait, bị chặn nhóm, thu hồi phiên, lỗi mạng) mới được
  kiểm bằng fake client; chưa có tài khoản thật nào bị @SpamBot gắn cờ để thử đầu
  cuối. Link mời và luồng tham gia nhóm cũng mới thử bằng fake client.
- Chưa thử với 10.000 phiên thật: chỉ khoảng 70 tài khoản dùng được, proxy thật
  khoảng 496 dòng và Telegram giới hạn tần suất theo IP.
