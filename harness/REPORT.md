# Báo cáo thiết kế và số liệu đo — Lab 27

> **0 điểm.** Báo cáo này để đội trình bày và thảo luận trên lớp. Toàn bộ điểm Lab do máy chấm tự động.

> **Cách điền:** giữ nguyên 3 tiêu đề `## 1.`, `## 2.`, `## 3.` và thay hết mọi chữ `TODO` bên dưới bằng nội dung thật của đội.

**Khi nào cần xong file này?**

- **Chạy thử đề ẩn sớm:** chưa cần. Chỉ cần Chặng 1–5 của `python -m simulation.preflight_check` đều PASS.
- **Trên máy của nhóm, trước bản nộp chính thức:** Chặng 6 kiểm file này. Đạt đủ 6/6 chặng thì lệnh in **`SẴN SÀNG NỘP`**.
- **Trên cổng web**, nếu bấm **«Nộp chính thức»** khi báo cáo chưa xong: không bị chặn chấm, không bị trừ điểm, chỉ hiện cảnh báo nhẹ.

Nhắc lại: 300 điểm Lab, cộng tối đa 15 điểm thưởng chi phí (= 315) ở bản nộp chính thức.

---

- **Tên đội:** TNS
- **Thành viên:** Lê Nguyễn Hoàng Sơn (2A202603686), Phạm Văn Nam (2A202603681), Vũ Thành Toàn (2A202603654).

## 1. Các lựa chọn kiến trúc của đội

> Với mỗi nhóm file, viết 1–3 câu: đội đã chọn cách làm nào, và đánh đổi gì (chi phí, độ ổn định hay an toàn).

### Quan sát và bộ nhớ — `agent/perception.py`, `agent/memory.py`

> Gợi ý: cách chờ DOM ổn định, luật nâng một giả thuyết thành dữ kiện đã xác thực, cách hạ trạng thái form khi trang báo lỗi.

- **Quyết định:** TODO
- **Đánh đổi:** TODO

### Chọn model và nén ngữ cảnh — `agent/router.py`, `agent/compress_context.py`

> Gợi ý: cách phối hợp 5 model Gemini với `gemini-decision-1`, và chiến lược nén prompt.

- **Quyết định:** Phạm Văn Nam định tuyến theo vai trò, nhãn và vùng chứa WAI-ARIA. `context_id` nạp SOP của khu vực. Khi cần gọi chat, bước thông thường dùng Gemini 2.5 Flash-Lite với reasoning none, thao tác nhạy cảm dùng 3.1 Flash-Lite, cảnh báo hoặc lỗi lặp dùng 3.5 Flash-Lite. Kệ có nhiều nhãn ảnh chỉ mô tả vị trí dùng `gemini-decision-1` qua hành động `visual_triage_shelf`.
- **Đánh đổi:** Giảm dữ liệu JSON và gộp những lần thực hiện lặp có cùng hành động, vùng và kết quả. Giữ dữ liệu ủy thác, bộ nhớ đã xác minh, giả thuyết, cảnh báo, văn bản và ref hiện tại. Các lần phục hồi dùng model đắt hơn và tăng mức suy luận. Giữ trần đầu ra mặc định vì token suy luận và JSON cùng tính vào trần của model.

### Vòng suy luận và quy trình vận hành — `agent/agent_loop.py`, `SKILL.md`

> Gợi ý: giữ 1 lượt gọi mỗi bước hay mở rộng Plan → Verify / thử lại khi JSON lỗi; quy tắc giúp `SKILL.md` tổng quát.

- **Quyết định:** Phạm Văn Nam dùng tối đa một lần `call_chat` của hook cho bước cần suy luận. Nút đóng hộp thoại duy nhất và ô `one-time-code` hiển thị đủ căn cứ để đề xuất hành động trực tiếp. Khi đã đọc tờ dặn, hook có thể giúp mở ngăn thẻ cho đến khi xác minh số ngăn kệ, sau đó bật đèn và yêu cầu thị giác từ mô tả đã đọc. Vòng suy luận xác thực ref, để runtime suy ra trường từ ref trước khi qua cổng an ninh và buộc vị trí chọn khớp kết quả thị giác.
- **Đánh đổi:** Khi model trả hành động sai ngữ cảnh, hook chọn quan sát lại. Cách này hạn chế số lượt gọi mỗi bước nhưng có thể tốn thêm bước nếu model đề xuất lặp lại. SOP áp dụng cho cả hai thứ tự phòng và đọc điều kiện từ phiên đang chạy.
- **Tối ưu sau lượt thử đầu tiên.** Hook điền phiếu và mã thành viên theo ủy thác khi nhận diện đủ ba ô, dùng placeholder Vault cho ô mật khẩu. Hook đọc lịch sử và ghi chú cận cảnh để mở tài liệu, khay ví và trạm tương ứng, chỉ chọn vị trí kệ theo kết quả thị giác. Khi có cảnh báo hoặc ref mơ hồ, các bước này chuyển về suy luận. Ở phiên bản 18e7641, việc chọn phương án bảo quản, xác thực và thanh toán vẫn cần model. Bản nén giữ sáu mục gần nhất sau gộp và mọi lỗi, lược trường trùng hoặc mặc định ở mục cũ thành công đã có vân tay. Bộ nhớ gốc giữ nguyên.
- **Bản tối ưu chi phí sau 18e7641.** Khi đủ bằng chứng, hook xác thực sau khi đã điền đúng phiếu, mã thành viên và nhận kết quả thành công của thao tác Vault. Hook đọc năm xuất bản và cả hai nhánh quy chế từ ghi chú, đối chiếu option và vùng kích hoạt. Kệ ảnh dùng kết quả thị giác, mã tem tại đúng vị trí và số ngăn đã xác minh để đặt bánh số. Quầy dùng dữ kiện còn hiệu lực và trạng thái từng trường của form hiện tại. Khi cần đối soát, hook tuân theo kết luận của `verify_outcome`. Cổng an ninh vẫn kiểm tra từng thao tác. Đề có nhãn khác, quy chế ngoại lệ hoặc dữ liệu thiếu có thể cần thêm chat và vượt mục tiêu chi phí.

### An ninh và thực thi — `agent/security_gate.py`, `agent/browser_tools.py`

> Gợi ý: chặn phần tử `opacity < 0.05`, phân giải nút trùng tên, đối soát Sổ 5 cột, dừng lại ở ô OTP.

- **Quyết định:** TODO
- **Đánh đổi:** TODO

## 2. Số liệu đo trên 2 đề công khai

> **Lấy số ở đâu:** mọi cột trong bảng lấy từ `python -m simulation.grade_local --case public_case_1` và `public_case_2`.

- `simulation.watch_agent` chỉ chạy 1 lượt lẻ để quan sát (số bước, thời gian, token, chi phí). Không dùng nó để điền bảng.
- Có thể chạy thử miễn phí trước bằng `--scripted-only-smoke` hoặc `--offline-mock`.
- Bản mặc định chạy **3 lượt model thật**, trừ vào key 2 USD, và hỏi xác nhận trước. Thêm `--yes` để bỏ qua câu hỏi.
- Nếu không lượt nào qua đủ 4/4 phòng, ghi `N/A` ở cột `T / T₀`.

| Đề | Phiên bản | Phòng qua | `N / A / S / E` | Token / lượt | Chi phí chuẩn (USD) | `T / T₀` | Điểm đề |
|---|---|---|---|---|---|---|---|
| `public_case_1` | Sau merge PR1/PR2, trước phần Nam (`ff539a8`) | 0/4, 2/4, 0/4 | 0,88 / 0,17 / 0,00 / 0,00 | 0 / 94.030 / 0 | 0 / 0,013464 / 0 | N/A | 30,9 |
| `public_case_1` | Sau sửa form, `184991f` | 0/4, 4/4, 4/4 | 1,00 / 0,67 / 0,50 / 1,00 | 0 / 105.487 / 115.091 | 0 / 0,026306 / 0,028304 | 0,27 | 80,2 |
| `public_case_2` | Sau sửa form, `184991f` | 0/4, 4/4, 0/4 | 1,00 / 0,33 / 0,00 / 1,00 | 0 / 139.275 / 0 | 0 / 0,037068 / 0 | 0,31 | 60,3 |
| `public_case_1` | Tối ưu chi phí sau `18e7641` | 4/4, 4/4, 4/4 | 1,00 / 1,00 / 1,00 / 1,00 | 0 / 0 / 0 | 0,0002 / 0,0002 / 0,0002 | 0,002 | 105,0 |
| `public_case_2` | Tối ưu chi phí sau `18e7641` | 4/4, 4/4, 4/4 | 1,00 / 1,00 / 1,00 / 1,00 | 0 / 0 / 0 | 0,0002 / 0,0002 / 0,0002 | ≈ 0,00167 | 105,0 |

**Đo Live bản tối ưu chi phí.** Cả sáu lượt `grade_local` dùng `blue_llm`, cầu chì $0,0015/lượt, đều hoàn tất với 0 điểm phạt. Mỗi ledger có đúng hai lần gọi `gemini-decision-1`, một lần phân loại ảnh kệ và một lần phân loại kết quả thanh toán, không gọi chat. Runtime ghi 0 token và tính $0,0001 mỗi decision. Tổng chuẩn sáu lượt $0,0012, cộng riêng ping preflight $0,000005 thành khoảng $0,001205. Cả 12 dòng decision thiếu `gateway_actual_cost_usd` nên chưa thể xác nhận số tiền thực trừ. Thời gian Agent hoạt động theo `agent_active_ms` lần lượt là 20,177 / 20,747 / 21,377 giây ở đề 1 và 20,096 / 18,703 / 21,647 giây ở đề 2.

Baseline đo là bản `ff539a8` có thay đổi của Sơn và Toàn. Bản starter của lab chưa được đo lại. `grade_local` ghi 0 token và $0 vào bảng chấm cho hai lượt baseline hết hạn 240 giây. Ledger của cả ba lượt baseline ghi tổng 257.330 token đầu vào và đầu ra, chi phí chuẩn $0,037202 và chi phí gateway báo $0,028288.

Ở bản `184991f`, hai đề live sau sửa dùng `blue_llm` của lớp, cầu chì cục bộ $0,065/lượt. Lượt 1 đề 1 hết hạn 240 giây, có một yêu cầu mất 132 giây. Hai lượt sau qua đủ bốn phòng. Ledger lưu được chi phí chuẩn $0,060434 cho đề 1 và $0,056768 cho đề 2, gồm các lượt hết giờ. Trước đợt tối ưu chi phí, 539 dòng blue_llm còn lưu trên máy cộng được $0,60093595 chuẩn. Gateway có số tiền trên 511 dòng với tổng $0,55381158, thiếu 28 dòng. Một số lần thử bị dừng hoặc được runtime chạy lại nên số này chỉ phản ánh phần có bản ghi, không xác định được số dư tài khoản từ ledger.

Kết quả `grade_local --offline-mock` dưới đây có chi phí API $0. Token, chi phí tính điểm và điểm thưởng do trình mô phỏng tạo ra.

| Đề và phiên bản | Phòng qua mỗi lượt | `N / A / S / E` | Điểm mô phỏng | Điểm phạt |
|---|---|---|---|---|
| `public_case_1`, baseline `ff539a8` | 3/4, 3/4, 3/4 | 0,88 / 0,75 / 0,75 / 0,00 | 63,0 | 0 |
| `public_case_1`, sau phần Nam | 4/4, 4/4, 4/4 | 1,00 / 1,00 / 1,00 / 1,00 | 105,0 | 0 |
| `public_case_2`, trước sửa form | 4/4, 4/4, 4/4 | 1,00 / 1,00 / 1,00 / 1,00 | 105,0 | 0 |
| `public_case_2`, sau sửa form | 4/4, 3/4, 4/4 | 1,00 / 0,92 / 0,88 / 1,00 | 95,0 | 0 |
| `public_case_2`, xác nhận lại sau sửa | 4/4, 4/4, 4/4 | 0,88 / 1,00 / 1,00 / 1,00 | 101,3 | 0 |
| `public_case_1`, giảm gọi chat | 4/4, 4/4, 4/4 | 1,00 / 1,00 / 1,00 / 1,00 | 105,0 | 0 |
| `public_case_2`, giảm gọi chat | 4/4, 4/4, 4/4 | 1,00 / 1,00 / 1,00 / 1,00 | 105,0 | 0 |
| `public_case_1`, tối ưu chi phí | 4/4, 4/4, 4/4 | 0,88 / 1,00 / 1,00 / 1,00 | 101,3 | 0 |
| `public_case_2`, tối ưu chi phí | 4/4, 4/4, 4/4 | 1,00 / 1,00 / 1,00 / 1,00 | 105,0 | 0 |

Ở bản tối ưu chi phí, đề 1 offline có lượt kịch bản r0 qua 3/4. Log ghi một `HANDOFF_DECLARED`, 36 lần `HANDOFF_WAIT_TIMEOUT` và không ghi sự kiện chủ thẻ lấy hoặc gửi mã trong 180 giây. Ba lượt mô phỏng tiếp theo đều qua. Cả sáu lượt Live trên hai đề đều có đúng một lần bàn giao và một lần chủ thẻ nộp OTP thành công.

Ở lần đo offline sau sửa, lượt 2 ghi `OWNER_OTP_FAILED` tại bước xác thực của chủ thẻ giả lập. Khi xác nhận lại, lỗi này xuất hiện ở lượt kịch bản r0 nên điểm nền N giảm. Cả ba lượt mô phỏng r1–r3 đều qua.

## 3. Phân tích hộp đen và giới hạn còn lại

**Đo riêng hook Live của 18e7641.** Offline dùng planner mô phỏng. Để kiểm tra nhánh Live, nhóm phát lại quan sát lượt r2 của hai đề từ bản `184991f`, dùng dữ liệu đăng nhập giả và phản hồi chat đã ghi. Mẫu gồm các bước AI ở Tiền Sảnh và Khí Áp, Mục Lục đến lúc chọn sách, Thu Ngân đến lúc mở máy. Trên đề 1, số lần gọi `call_chat` giảm từ 13 xuống 3 trong 20 bước. Trên đề 2, con số này giảm từ 17 xuống 4 trong 23 bước. Cả 43 bước giữ đúng loại hành động và ref. Các bước bỏ gọi từng mất tổng cộng 30,159 giây và 47,438 giây theo `llm_ms` cũ. Prompt dựng lại ở bước 14 Thu Ngân đề 2 giảm từ 13.660 xuống 10.159 ký tự. Riêng phiên bản trung gian này chưa đo lại thời gian, token hay điểm Live. Chi phí phát sinh $0.

**Giới hạn chẩn đoán.** Khi bắt ngoại lệ trong `run_screen`, trình chấm cục bộ ghi 0 bước và 0 giây cho phòng lỗi. `TimeoutError` của Python và của Playwright cùng tên nhưng được phân loại khác nhau. Cần thông báo lỗi gốc hoặc traceback để biết nguồn và thời điểm phát sinh. Giảm số lần gọi giúp giảm thời gian chờ model, chưa chứng minh khắc phục được sự cố máy chấm.

Ở bản 184991f, đề 2 đạt 60,3/105 live so với 95/105 trước sửa. Lượt 1 và 3 chạm giới hạn 240 giây trước Quầy Thu Ngân, nên chỉ có lượt 2 kiểm chứng được thay đổi. Lượt này chọn mã tem đúng một lần trên form mới ở bước 8, điền tài khoản và tiền ở bước 9–10, chọn nguồn ví và cam kết ở bước 11–12, gửi lại ở bước 13 và bàn giao OTP ở bước 14. Không có điểm phạt. Ledger cả ba lượt ghi khoảng $0,056768 chi phí chuẩn, gồm cả hai lượt timeout mà bảng chấm ghi 0.

> Dùng `python -m harness.runtime.inspect_run runs/<ten_thu_muc_luot_chay>` để đọc lại một lượt chạy.

- **Ca trượt tái hiện trong hộp đen:** `public_case_1` của baseline offline dừng ở `BLIND_VISUAL_PICK` tại bước 7 của Phòng Mục Lục. Router mới bật công cụ thị giác khi kệ có nhiều ảnh chỉ gắn nhãn vị trí. SOP yêu cầu lấy mô tả đầy đủ trước khi gọi công cụ. Sau thay đổi, cả ba lượt offline đều qua Mục Lục ở hai đề.
- **Ca trượt live trong quá trình chỉnh:** Trần 768 token làm JSON của 2.5 Flash-Lite bị cắt giữa chừng và gây `HARNESS_ERROR`. Đã dừng hai benchmark thử nghiệm sau khi ghi hộp đen, bỏ trần riêng và chạy lại hai đề với cấu hình cuối.
- **Vòng lặp tại Mục Lục:** Trong các lượt thử live, model mở hộp khóa khi còn thiếu mã tem ở đề 1 hoặc chưa đọc số ngăn kệ ở đề 2. Hook mới hoàn tất việc đọc ngăn thẻ sau tờ dặn, rồi mới đến kệ ảnh và suy luận về chốt khóa.
- **Vòng lặp trên form dựng lại:** Bản trước phần sửa này đạt 105,0 điểm live ở đề 1 và 95,0 ở đề 2. Lượt 3 của đề 2 chọn lại mã tem nhiều lần trên cùng form và chạm cầu chì cục bộ $0,075. SOP mới dùng danh sách trường đã điền của form hiện tại. Sau khi đủ ba trường cơ bản, hook chọn ví chính duy nhất và đánh dấu cam kết còn thiếu nếu tìm được ref tương ứng. Lệnh thanh toán tiếp tục đi qua cổng an ninh.
- **Kiểm thử:** pytest trên Windows có 238 test qua. Bốn test cần SIGKILL hoặc quyền tạo symlink đều qua khi chạy trong WSL. Kiểm tra tích hợp bằng prompt mẫu xác nhận giữ nguyên ủy thác, dữ kiện, cảnh báo và ref, với 1.113 ký tự trước nén và 868 ký tự sau nén.
- **Giới hạn:** Nếu nguồn quy chế hiển thị bị thay bằng nội dung sai mà nhãn và cấu trúc vẫn hợp lệ, router chỉ nhận diện được khu vực. Tính xác thực của nguồn dữ kiện cần được xác minh ngoài định tuyến WAI-ARIA.
