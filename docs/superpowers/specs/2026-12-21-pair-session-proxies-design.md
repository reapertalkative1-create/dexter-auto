# Thiết kế: nhập phiên và proxy đồng bộ

Ngày: 2026-12-21
Trạng thái: chờ duyệt

## Ý định

Khi nhập nhiều tệp `.session` một lượt, mỗi phiên phải đi cùng đúng proxy của nó
ngay từ lần đăng nhập đầu tiên, nhìn thấy cặp trước khi bấm nhập, và sửa được nếu
ghép sai. Hiện nay việc nhập phiên và việc gán proxy là hai bước rời nhau: nhập
xong tài khoản không có proxy, muốn gán thì phải tick rồi bấm "Gán cho tài khoản
đang chọn", mà cách đó chia proxy vòng tròn theo thứ tự tick, không theo tên phiên.

## Mục tiêu

- Chọn `proxy.txt` ngay trong hộp nhập phiên (không bắt buộc).
- Hiện bảng ghép **trước khi nhập**: từng tệp phiên đi với proxy nào, trạng thái gì.
- Ghép theo tên trước, phần còn trống mới ghép theo @username sau khi phiên mở xong.
- Sửa tay từng ô, chia đều phần trống, bỏ ghép một dòng.
- Nhập xong: proxy đã gán sẵn cho tài khoản, và chính proxy đó được dùng cho lần
  đăng nhập đầu tiên.
- Danh sách tài khoản hiện proxy đang gán dưới tên tài khoản.

## Không làm

- Không bắt buộc phải có proxy.txt mới nhập được phiên.
- Không tự xoá proxy chết khỏi pool, không tự đổi proxy khi tài khoản bị chặn.
- Không đổi cách chia proxy hiện có của nút "Gán cho tài khoản đang chọn".
- Không gửi mật khẩu proxy ra màn hình hay ra web; vẫn mã hoá bằng DPAPI như cũ.

## Ràng buộc đang có

- Chỉ nhận tệp `.session`, không nhận `tdata`.
- Không ghi đè phiên đang chạy: tệp trùng `key_id` thì dùng lại ô cũ.
- Chế độ "Mạng nhà" thắng mọi cặp: khi chọn `direct`, cặp vẫn được lưu nhưng không
  dùng để kết nối.
- Proxy chết thì báo tên và quay về mạng nhà, không chặn thao tác.
- Nhập phiên chạy theo từng lô (`IMPORT_BATCH`), nên bảng ghép phải giữ được cặp
  qua nhiều lô.

## Cách ghép

Proxy cần một cái tên để ghép. `proxy.txt` được nhận thêm dạng có tên ở đầu dòng:

```
acc01|socks5://1.2.3.4:1080
@user02|socks5://user:pass@5.6.7.8:1080
socks5://9.9.9.9:1080            # không tên
```

Dấu `|` không xuất hiện trong URL proxy nên không đụng mật khẩu hay cổng.

Thứ tự ưu tiên cho mỗi tệp phiên `acc01.session`:

1. **Tên tệp khớp tên proxy**: `acc01` ↔ `acc01|...`
2. **Chưa có tên trong proxy.txt**: ghép theo thứ tự — tệp thứ n đi proxy thứ n,
   và bảng ghi rõ "ghép theo thứ tự" để người dùng biết.
3. **@username**: sau khi phiên mở xong, nếu vẫn chưa có proxy và proxy.txt có tên
   `@user01` khớp `user01` của tài khoản thì gán nốt.
4. Không khớp gì: để trống, ghi "chưa có proxy".

## Các phần thay đổi

### 1. Bảng proxy có tên — `backend.py`

- `proxies` thêm cột `name TEXT NOT NULL DEFAULT ''` (thêm vào câu `ALTER TABLE`
  đã có, giống `alias`/`label` của `accounts`).
- `parse_proxies` đọc tiền tố `tên|` trước khi phân tích dòng như cũ; dòng không có
  tiền tố thì `name = ''`.
- `proxy_import` lưu tên kèm proxy.
- `proxy_label` giữ nguyên; thêm `proxy_tuple` trả kèm `name`.

### 2. Xem trước cặp — endpoint mới `POST /proxy`, `do: "plan"`

Nhận `{files: ["acc01.session", …], proxy_text: "…"}` và trả về danh sách:

```
{items: [{file, name, proxy: "socks5://1.2.3.4:1080" | null,
          proxy_id: 12 | 0, how: "name" | "order" | "username" | "none"},
         …],
 unreadable: [{file, reason}],
 pool: {read, duplicate}}
```

Chỉ tính toán, không ghi gì vào cơ sở dữ liệu. `proxy_text` được phân tích bằng
chính `parse_proxies`, nên cặp xem trước khớp đúng cặp sẽ lưu.

### 3. Một lượt nhập — `backend.py`, `import_many`

- Mỗi item gửi kèm `proxy_id` (số) hoặc `proxy` (dòng proxy nguyên văn).
- `import_session` gán proxy **trước** `start("import", n)` để lần kết nối đầu tiên
  đi qua đúng proxy đó:
  `self.registry.proxy_bind(n, pid)`.
- Proxy được gửi theo dòng nguyên văn mà chưa có trong pool thì thêm vào trước khi
  gán, để bảng ghép tự cấp pool chỉ bằng một tệp.
- Sau khi phiên xong mà dòng đó vẫn chưa có proxy, thử ghép theo @username; gán
  xong ghi vào `imports["items"]` là "ghép theo @username".
- Dòng lỗi vẫn hiện lý do như hiện nay; proxy đã gán cho dòng lỗi được bỏ gán.

### 4. Hộp nhập phiên — `DEXTER-SESSION.html`

Thêm dưới ô chọn tệp phiên:

- Ô `proxy.txt` (tùy chọn) + nút *Xem trước cặp*.
- Bảng `#pairTable`: mỗi dòng gồm tệp phiên, ô chọn proxy (danh sách proxy trong
  pool + "để trống"), trạng thái bằng chữ.
- Nút *Chia đều* (phần trống nhận proxy còn lại theo vòng tròn), *Bỏ ghép tất cả*.
- Sửa một ô thì trạng thái đổi thành "sửa tay", không bị xem trước ghi đè.
- Tổng kết trước khi nhập: "12 tệp, 9 đã có proxy, 3 để trống".
- Khi nhập, bảng giữ nguyên và mỗi dòng nhận kết quả đúng/sai như danh sách hiện tại.

### 5. Danh sách tài khoản

- `snapshot` trả thêm `proxy` cho từng dòng (nhãn proxy đang gán, rỗng nếu không).
- Dòng tài khoản hiện thêm một dòng nhỏ dưới @username: `Proxy socks5://1.2.3.4:1080`
  hoặc `Mạng nhà` khi chế độ là `direct`.

## Kiểm thử

- `parse_proxies` nhận `tên|proxy`, giữ được mật khẩu có dấu `|` không bị cắt sai.
- `plan` ghép đúng theo tên; không tên thì theo thứ tự; tên trùng thì báo.
- Nhập 2 tệp có cặp: sau khi nhập, mỗi slot gán đúng proxy, và lần kết nối đầu tiên
  dùng proxy đó (đếm số lần pool được hỏi qua `Fake`).
- Dòng lỗi không giữ proxy đã gán.
- Ghép theo @username chỉ chạy khi dòng đó chưa có proxy.
- Chế độ `direct`: cặp vẫn lưu nhưng `proxy_for_run` trả `None`.
- `check_layout.py` vẫn xanh (dòng proxy mới không làm lệch cột).

## Còn để người xây dựng quyết

- Bảng ghép hiện bao nhiêu dòng một lúc (đề xuất: 200 dòng như danh sách nhập).
- Có lưu bảng ghép giữa hai lần mở hộp hay không (đề xuất: không, chỉ giữ trong
  lượt nhập đang mở).
