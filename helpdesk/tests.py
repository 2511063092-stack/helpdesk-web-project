import time
from datetime import timedelta
from unittest.mock import patch

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .models import Category, Notification, Ticket, TicketHistory, User


class HelpdeskFullSpecificationTests(TestCase):
    """Bộ kiểm thử tự động với 11 ca kiểm thử (TC01 - TC11)"""

    def setUp(self):
        """Khởi tạo đúng 5 vai trò kiểm thử (2 nhân viên, 2 kỹ thuật viên, 1 quản lý)."""
        self.password = 'Demo@12345'
        self.nv1 = User.objects.create_user(
            username='nv1', password=self.password, role=User.Role.EMPLOYEE
        )
        self.nv2 = User.objects.create_user(
            username='nv2', password=self.password, role=User.Role.EMPLOYEE
        )
        self.ktv1 = User.objects.create_user(
            username='ktv1', password=self.password, role=User.Role.TECH
        )
        self.ktv2 = User.objects.create_user(
            username='ktv2', password=self.password, role=User.Role.TECH
        )
        self.ql1 = User.objects.create_user(
            username='ql1', password=self.password, role=User.Role.MANAGER
        )
        self.cat_net = Category.objects.create(code='NET', name='Mạng và Internet')
        self.cat_pc = Category.objects.create(code='PC', name='Máy tính và thiết bị')

    def test_tc01_login_valid_and_invalid(self):
        """TC01: Đăng nhập sai mật khẩu bị chặn, đăng nhập đúng chuyển tới danh sách."""
        login_url = reverse('login')

        res_fail = self.client.post(
            login_url, {'username': 'nv1', 'password': 'SaiMatKhau123'}
        )
        self.assertEqual(res_fail.status_code, 200)
        self.assertFalse(res_fail.wsgi_request.user.is_authenticated)

        res_ok = self.client.post(
            login_url, {'username': 'nv1', 'password': self.password}
        )
        self.assertRedirects(res_ok, reverse('ticket_list'))
        self.assertTrue(res_ok.wsgi_request.user.is_authenticated)

    def test_tc02_create_ticket_valid_and_missing_fields(self):
        """TC02 (AC01 & AC02): Thiếu tiêu đề/mô tả báo lỗi và không lưu; đủ thông tin tự sinh mã duy nhất."""
        self.client.force_login(self.nv1)
        create_url = reverse('ticket_create')

        # Thiếu tiêu đề và mô tả -> không được lưu vào DB
        res_invalid = self.client.post(
            create_url, {'title': '   ', 'category': self.cat_pc.id, 'description': ''}
        )
        self.assertEqual(res_invalid.status_code, 200)
        self.assertEqual(Ticket.objects.count(), 0)

        # Gửi đủ thông tin -> lưu thành công, sinh mã duy nhất và ghi lịch sử
        res_valid = self.client.post(
            create_url,
            {
                'title': 'Không kết nối được máy in',
                'category': self.cat_pc.id,
                'description': 'Máy tính không tìm thấy máy in của phòng.',
            },
        )
        self.assertRedirects(res_valid, reverse('ticket_list'))
        ticket = Ticket.objects.get(title='Không kết nối được máy in')
        self.assertEqual(ticket.code, f'HD-{ticket.id:03d}')
        self.assertEqual(ticket.created_by, self.nv1)
        self.assertEqual(ticket.status, Ticket.Status.NEW)
        self.assertEqual(TicketHistory.objects.filter(ticket=ticket).count(), 1)

    def test_tc03_employee_cannot_view_other_ticket(self):
        """TC03 (AC06): Nhân viên bị chặn 403 khi mở trực tiếp URL phiếu của người khác."""
        other_ticket = Ticket.objects.create(
            title='Lỗi phần mềm kế toán',
            description='Bị treo khi xuất báo cáo',
            category=self.cat_pc,
            created_by=self.nv2,
        )

        self.client.force_login(self.nv1)
        res_detail = self.client.get(reverse('ticket_detail', args=[other_ticket.pk]))
        self.assertEqual(res_detail.status_code, 403)

        res_list = self.client.get(reverse('ticket_list'))
        self.assertNotIn(other_ticket, res_list.context['tickets'])

        # Nhân viên cũng bị chặn 403 khi cố POST cập nhật phiếu Mới tạo của chính mình
        own_ticket = Ticket.objects.create(
            title='Lỗi bàn phím',
            description='Liệt phím Enter',
            category=self.cat_pc,
            created_by=self.nv1,
        )
        res_post_own = self.client.post(
            reverse('ticket_detail', args=[own_ticket.pk]),
            {'assigned_to': self.ktv1.id, 'status': Ticket.Status.ASSIGNED},
        )
        self.assertEqual(res_post_own.status_code, 403)

    def test_tc04_manager_assign_active_tech_and_reject_inactive(self):
        """TC04 (AC03): Quản lý chỉ phân công được KTV đang hoạt động; lưu phân công + lịch sử + thông báo."""
        inactive_tech = User.objects.create_user(
            username='ktv_off',
            password=self.password,
            role=User.Role.TECH,
            is_active=False,
        )
        ticket = Ticket.objects.create(
            title='Mất mạng tầng 2',
            description='Không truy cập được mạng nội bộ',
            category=self.cat_net,
            created_by=self.nv1,
        )

        self.client.force_login(self.ql1)
        detail_url = reverse('ticket_detail', args=[ticket.pk])

        # Chọn KTV đã khóa (is_active=False) -> bị từ chối
        res_inactive = self.client.post(
            detail_url,
            {
                'assigned_to': inactive_tech.id,
                'status': Ticket.Status.ASSIGNED,
                'due_date': '2026-12-31',
            },
        )
        self.assertEqual(res_inactive.status_code, 200)
        ticket.refresh_from_db()
        self.assertEqual(ticket.status, Ticket.Status.NEW)

        # Chọn KTV đang hoạt động (ktv1) -> thành công
        res_ok = self.client.post(
            detail_url,
            {
                'assigned_to': self.ktv1.id,
                'status': Ticket.Status.ASSIGNED,
                'due_date': '2026-12-31',
            },
        )
        self.assertRedirects(res_ok, detail_url)
        ticket.refresh_from_db()
        self.assertEqual(ticket.assigned_to, self.ktv1)
        self.assertEqual(ticket.status, Ticket.Status.ASSIGNED)
        self.assertTrue(
            Notification.objects.filter(recipient=self.ktv1, ticket=ticket).exists()
        )
        self.assertTrue(
            Notification.objects.filter(recipient=self.nv1, ticket=ticket).exists()
        )

    def test_tc05_tech_cannot_edit_unassigned_ticket(self):
        """TC05: Kỹ thuật viên bị từ chối (403) khi xem hoặc sửa việc giao cho người khác."""
        ticket = Ticket.objects.create(
            title='Lỗi đường truyền VPN',
            description='Không đăng nhập được VPN từ xa',
            category=self.cat_net,
            created_by=self.nv1,
            assigned_to=self.ktv1,
            status=Ticket.Status.ASSIGNED,
        )

        self.client.force_login(self.ktv2)
        detail_url = reverse('ticket_detail', args=[ticket.pk])

        self.assertEqual(self.client.get(detail_url).status_code, 403)
        res_post = self.client.post(
            detail_url,
            {'status': Ticket.Status.IN_PROGRESS, 'resolution_note': 'Cố sửa trái quyền'},
        )
        self.assertEqual(res_post.status_code, 403)

        ticket.refresh_from_db()
        self.assertEqual(ticket.status, Ticket.Status.ASSIGNED)

    def test_tc06_status_transitions_and_closed_lock(self):
        """TC06 (AC04): Chấp nhận chuyển trạng thái đúng quy trình, từ chối nhảy cóc và khóa phiếu Đã đóng."""
        ticket = Ticket.objects.create(
            title='Hỏng ổ cứng',
            description='Máy báo lỗi SMART khi khởi động',
            category=self.cat_pc,
            created_by=self.nv1,
        )
        detail_url = reverse('ticket_detail', args=[ticket.pk])

        # Quản lý cố nhảy từ Mới tạo -> Đã đóng => bị chặn
        self.client.force_login(self.ql1)
        self.client.post(
            detail_url,
            {'assigned_to': self.ktv1.id, 'status': Ticket.Status.CLOSED},
        )
        ticket.refresh_from_db()
        self.assertEqual(ticket.status, Ticket.Status.NEW)

        # Chuyển đúng sang Đã phân công -> KTV cố nhảy thẳng sang Đã giải quyết => bị chặn
        ticket.assigned_to = self.ktv1
        ticket.status = Ticket.Status.ASSIGNED
        ticket.save()

        self.client.force_login(self.ktv1)
        self.client.post(
            detail_url,
            {'status': Ticket.Status.RESOLVED, 'resolution_note': 'Nhảy cóc'},
        )
        ticket.refresh_from_db()
        self.assertEqual(ticket.status, Ticket.Status.ASSIGNED)

        # KTV bắt đầu Đang xử lý -> cố chuyển Đã giải quyết nhưng để trống kết quả => bị chặn
        self.client.post(detail_url, {'status': Ticket.Status.IN_PROGRESS, 'resolution_note': ''})
        ticket.refresh_from_db()
        self.assertEqual(ticket.status, Ticket.Status.IN_PROGRESS)

        res_blank_note = self.client.post(
            detail_url, {'status': Ticket.Status.RESOLVED, 'resolution_note': '   '}
        )
        self.assertEqual(res_blank_note.status_code, 200)
        self.assertEqual(res_blank_note.context['ticket'].status, Ticket.Status.IN_PROGRESS)
        ticket.refresh_from_db()
        self.assertEqual(ticket.status, Ticket.Status.IN_PROGRESS)

        # Phiếu Đã đóng -> mọi POST cập nhật đều bị chặn 403
        ticket.status = Ticket.Status.CLOSED
        ticket.save()
        self.client.force_login(self.ql1)
        res_closed = self.client.post(
            detail_url, {'assigned_to': self.ktv2.id, 'status': Ticket.Status.IN_PROGRESS}
        )
        self.assertEqual(res_closed.status_code, 403)

    def test_tc07_creator_rework_then_confirm_close(self):
        """TC07 (AC05): Người gửi yêu cầu xử lý lại (bắt buộc có lý do) -> quay về Đang xử lý, sau đó xác nhận đóng."""
        ticket = Ticket.objects.create(
            title='Lỗi phông chữ văn bản',
            description='Mở file Word bị lỗi font',
            category=self.cat_pc,
            created_by=self.nv1,
            assigned_to=self.ktv1,
            status=Ticket.Status.RESOLVED,
            resolution_note='Đã cài đặt lại bộ font chuẩn.',
        )
        detail_url = reverse('ticket_detail', args=[ticket.pk])

        self.client.force_login(self.nv1)

        # Bấm xử lý lại nhưng để trống lý do -> bị từ chối
        res_empty = self.client.post(detail_url, {'decision': 'reopen', 'reason': '  '})
        self.assertEqual(res_empty.status_code, 200)
        ticket.refresh_from_db()
        self.assertEqual(ticket.status, Ticket.Status.RESOLVED)

        # Ghi rõ lý do xử lý lại (kể cả lý do dài > 255 ký tự) -> quay về Đang xử lý và cắt gọn thông báo
        long_reason = 'Một số file cũ vẫn còn lỗi font. ' + ('Chi tiết bổ sung ' * 20)
        res_reopen = self.client.post(
            detail_url,
            {'decision': 'reopen', 'reason': long_reason},
        )
        self.assertRedirects(res_reopen, detail_url)
        ticket.refresh_from_db()
        self.assertEqual(ticket.status, Ticket.Status.IN_PROGRESS)
        reopen_notif = Notification.objects.filter(
            recipient=self.ktv1, ticket=ticket, message__icontains='xử lý lại'
        ).first()
        self.assertIsNotNone(reopen_notif)
        self.assertLessEqual(len(reopen_notif.message), 255)
        self.assertEqual(
            TicketHistory.objects.filter(ticket=ticket).latest('id').note,
            long_reason.strip(),
        )

        # KTV xử lý lại xong chuyển sang Đã giải quyết
        self.client.force_login(self.ktv1)
        self.client.post(
            detail_url,
            {
                'status': Ticket.Status.RESOLVED,
                'resolution_note': 'Đã bổ sung đầy đủ bộ font VNI và TCVN3.',
            },
        )
        ticket.refresh_from_db()
        self.assertEqual(ticket.status, Ticket.Status.RESOLVED)

        # Người gửi xác nhận đóng -> chuyển sang Đã đóng
        self.client.force_login(self.nv1)
        res_close = self.client.post(detail_url, {'decision': 'close', 'reason': ''})
        self.assertRedirects(res_close, detail_url)
        ticket.refresh_from_db()
        self.assertEqual(ticket.status, Ticket.Status.CLOSED)

    def test_tc08_history_and_notification_privacy(self):
        """TC08: Thông báo ghi đúng người nhận, đánh dấu đã đọc và chặn người khác đọc hộ (404)."""
        ticket = Ticket.objects.create(
            title='Lỗi chuột không dây',
            description='Đơ con trỏ liên tục',
            category=self.cat_pc,
            created_by=self.nv1,
            assigned_to=self.ktv1,
        )
        notif = Notification.objects.create(
            recipient=self.ktv1,
            ticket=ticket,
            message=f'Bạn được giao phiếu {ticket.code}',
        )

        # Người khác cố mở link đọc thông báo -> 404
        self.client.force_login(self.nv1)
        self.assertEqual(
            self.client.get(reverse('notification_read', args=[notif.pk])).status_code,
            404,
        )

        # Đúng người nhận mở -> chuyển tới chi tiết phiếu và đổi is_read=True
        self.client.force_login(self.ktv1)
        res_ok = self.client.get(reverse('notification_read', args=[notif.pk]))
        self.assertRedirects(res_ok, reverse('ticket_detail', args=[ticket.pk]))
        notif.refresh_from_db()
        self.assertTrue(notif.is_read)

    def test_tc09_dashboard_10_sample_tickets_and_date_filter(self):
        """TC09 (AC07): Thống kê khớp đúng bộ 10 phiếu mẫu (3-2-2-2-1) và hỗ trợ lọc theo thời gian."""
        sample_statuses = (
            [Ticket.Status.NEW] * 3
            + [Ticket.Status.ASSIGNED] * 2
            + [Ticket.Status.IN_PROGRESS] * 2
            + [Ticket.Status.RESOLVED] * 2
            + [Ticket.Status.CLOSED] * 1
        )
        for idx, st in enumerate(sample_statuses, start=1):
            Ticket.objects.create(
                title=f'Sự cố mẫu số {idx}',
                description=f'Mô tả chi tiết sự cố {idx}',
                category=self.cat_pc if idx % 2 == 0 else self.cat_net,
                created_by=self.nv1,
                assigned_to=None if st == Ticket.Status.NEW else self.ktv1,
                status=st,
            )

        # Nhân viên và Kỹ thuật viên không được xem Dashboard
        self.client.force_login(self.nv1)
        self.assertEqual(self.client.get(reverse('dashboard')).status_code, 403)
        self.client.force_login(self.ktv1)
        self.assertEqual(self.client.get(reverse('dashboard')).status_code, 403)

        # Quản lý xem Dashboard khớp đúng 10 phiếu (3-2-2-2-1)
        self.client.force_login(self.ql1)
        res = self.client.get(reverse('dashboard'))
        self.assertEqual(res.status_code, 200)
        stats = res.context['stats']
        self.assertEqual(stats['total'], 10)
        self.assertEqual(stats['new'], 3)
        self.assertEqual(stats['assigned'], 2)
        self.assertEqual(stats['in_progress'], 2)
        self.assertEqual(stats['resolved'], 2)
        self.assertEqual(stats['closed'], 1)

        # Lọc từ ngày mai trở đi -> kết quả thống kê về 0
        tomorrow = (timezone.localdate() + timedelta(days=1)).isoformat()
        res_filtered = self.client.get(reverse('dashboard'), {'date_from': tomorrow})
        self.assertEqual(res_filtered.context['stats']['total'], 0)

        # Truyền ngày sai định dạng -> hiển thị thông báo lỗi date_error
        res_bad_date = self.client.get(reverse('dashboard'), {'date_from': '2026-99-99'})
        self.assertTrue(res_bad_date.context['date_error'])

    def test_tc10_atomic_transaction_and_persistence(self):
        """TC10 (AC08): Dữ liệu lưu bền vững và tự động rollback toàn bộ nếu ghi lịch sử gặp lỗi."""
        self.client.force_login(self.nv1)

        # Giả lập lỗi giữa chừng khi ghi lịch sử -> phiếu không được lưu nửa vời
        with patch(
            'helpdesk.views.TicketHistory.objects.create',
            side_effect=RuntimeError('Lỗi ghi DB giả lập'),
        ):
            with self.assertRaises(RuntimeError):
                self.client.post(
                    reverse('ticket_create'),
                    {
                        'title': 'Kiểm tra transaction atomic',
                        'category': self.cat_net.id,
                        'description': 'Phải hủy toàn bộ nếu lưu lịch sử lỗi.',
                    },
                )
        self.assertEqual(Ticket.objects.count(), 0)

        # Lưu bình thường -> truy vấn lại từ DB vẫn giữ nguyên bản ghi
        created = Ticket.objects.create(
            title='Kiểm tra bền vững dữ liệu',
            description='Dữ liệu vẫn còn nguyên khi đọc lại.',
            category=self.cat_net,
            created_by=self.nv1,
        )
        reloaded = Ticket.objects.get(pk=created.pk)
        self.assertEqual(reloaded.title, 'Kiểm tra bền vững dữ liệu')

        # Giả lập lỗi ghi lịch sử trong ticket_detail -> rollback toàn bộ phân công và thông báo
        self.client.force_login(self.ql1)
        with patch(
            'helpdesk.views.TicketHistory.objects.create',
            side_effect=RuntimeError('Lỗi ghi lịch sử ticket_detail'),
        ):
            with self.assertRaises(RuntimeError):
                self.client.post(
                    reverse('ticket_detail', args=[created.pk]),
                    {'assigned_to': self.ktv1.id, 'status': Ticket.Status.ASSIGNED},
                )
        created.refresh_from_db()
        self.assertEqual(created.status, Ticket.Status.NEW)
        self.assertIsNone(created.assigned_to)
        self.assertEqual(Notification.objects.filter(ticket=created).count(), 0)

    def test_tc11_list_100_tickets_under_3_seconds(self):
        """TC11: Mở danh sách 100 yêu cầu phải hoàn thành trong thời gian tối đa 3 giây."""
        bulk_tickets = [
            Ticket(
                code=f'HD-P{i:03d}',
                title=f'Yêu cầu hiệu năng #{i}',
                description=f'Mô tả sự cố hiệu năng số {i}',
                category=self.cat_net if i % 2 == 0 else self.cat_pc,
                created_by=self.nv1 if i % 2 == 0 else self.nv2,
                assigned_to=self.ktv1 if i % 2 == 0 else self.ktv2,
                status=Ticket.Status.IN_PROGRESS,
            )
            for i in range(1, 101)
        ]
        Ticket.objects.bulk_create(bulk_tickets)

        self.client.force_login(self.ql1)
        start = time.perf_counter()
        response = self.client.get(reverse('ticket_list'))
        elapsed = time.perf_counter() - start

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.context['tickets']), 100)
        self.assertLessEqual(
            elapsed,
            3.0,
            f'Thời gian mở danh sách 100 yêu cầu ({elapsed:.3f}s) vượt quá mục tiêu 3 giây.',
        )