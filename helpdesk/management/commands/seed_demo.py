from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from helpdesk.models import Category, Notification, Ticket, TicketHistory, User


class Command(BaseCommand):
    help = 'Khởi tạo dữ liệu demo chuẩn (5 tài khoản, 4 danh mục, 10 yêu cầu mẫu 3-2-2-2-1).'

    def add_arguments(self, parser):
        parser.add_argument(
            '--reset',
            action='store_true',
            help='Xóa toàn bộ phiếu/lịch sử/thông báo cũ trước khi tạo đúng 10 phiếu mẫu.',
        )

    def handle(self, *args, **options):
        if options['reset'] and not settings.DEBUG:
            raise CommandError(
                'Không cho phép chạy --reset khi DEBUG=False để bảo vệ dữ liệu vận hành.'
            )

        with transaction.atomic():
            # 1. Tạo 5 tài khoản demo (2 nhân viên, 2 kỹ thuật viên, 1 quản lý)
            demo_users_spec = [
                ('nv1', 'Nguyễn Văn', 'An', User.Role.EMPLOYEE),
                ('nv2', 'Lê Thị', 'Mai', User.Role.EMPLOYEE),
                ('ktv1', 'Trần Văn', 'Bình', User.Role.TECH),
                ('ktv2', 'Phạm Minh', 'Cường', User.Role.TECH),
                ('ql1', 'Hoàng Đức', 'Quản lý', User.Role.MANAGER),
            ]
            users = {}
            for username, first_name, last_name, role in demo_users_spec:
                user, created = User.objects.get_or_create(
                    username=username,
                    defaults={
                        'first_name': first_name,
                        'last_name': last_name,
                        'role': role,
                        'is_active': True,
                    },
                )
                if created:
                    user.set_password('Demo@12345')
                    user.save()
                else:
                    user.role = role
                    user.is_active = True
                    user.save(update_fields=['role', 'is_active'])
                users[username] = user

            # 2. Tạo 4 danh mục sự cố CNTT phổ biến
            categories_spec = [
                ('PC', 'Máy tính và thiết bị'),
                ('NET', 'Mạng và Internet'),
                ('SOFT', 'Phần mềm ứng dụng'),
                ('ACC', 'Tài khoản nội bộ'),
            ]
            cats = {}
            for code, name in categories_spec:
                cat, _ = Category.objects.get_or_create(
                    code=code, defaults={'name': name}
                )
                cats[code] = cat

            # 3. Kiểm tra tùy chọn reset trước khi tạo 10 phiếu mẫu chuẩn AC07 / TC09
            if options['reset']:
                Notification.objects.all().delete()
                TicketHistory.objects.all().delete()
                Ticket.objects.all().delete()
            elif Ticket.objects.exists():
                self.stdout.write(
                    self.style.WARNING(
                        'Cơ sở dữ liệu đã có yêu cầu. Chạy "python manage.py seed_demo --reset" '
                        'nếu bạn muốn làm mới đúng bộ 10 phiếu mẫu (3-2-2-2-1).'
                    )
                )
                return

            today = timezone.localdate()
            yesterday = today - timedelta(days=1)
            next_week = today + timedelta(days=3)

            # Đúng 10 phiếu mẫu: 3 Mới tạo, 2 Đã phân công, 2 Đang xử lý, 2 Đã giải quyết, 1 Đã đóng
            tickets_spec = [
                # 3 Mới tạo
                ('Không kết nối được máy in phòng kế toán', 'PC', 'nv1', None, Ticket.Status.NEW, None, ''),
                ('Yêu cầu cấp tài khoản email cho nhân sự mới', 'ACC', 'nv2', None, Ticket.Status.NEW, None, ''),
                ('Wifi tầng 3 kết nối chập chờn', 'NET', 'nv1', None, Ticket.Status.NEW, None, ''),
                # 2 Đã phân công
                ('Cài đặt phần mềm kế toán MISA', 'SOFT', 'nv2', 'ktv1', Ticket.Status.ASSIGNED, next_week, ''),
                ('Màn hình máy tính bị nhấp nháy', 'PC', 'nv1', 'ktv2', Ticket.Status.ASSIGNED, next_week, ''),
                # 2 Đang xử lý (gồm 1 phiếu quá hạn hôm qua để minh họa bảng cảnh báo Dashboard)
                ('Lỗi không truy cập được thư mục dùng chung', 'NET', 'nv1', 'ktv1', Ticket.Status.IN_PROGRESS, yesterday, 'Đang kiểm tra phân quyền NAS.'),
                ('Laptop chạy chậm và quạt kêu to', 'PC', 'nv2', 'ktv2', Ticket.Status.IN_PROGRESS, next_week, 'Đang kiểm tra ổ cứng và vệ sinh máy.'),
                # 2 Đã giải quyết (đang chờ nv1/nv2 xác nhận đóng hoặc yêu cầu xử lý lại)
                ('Lỗi font chữ khi mở tài liệu Word cũ', 'SOFT', 'nv1', 'ktv1', Ticket.Status.RESOLVED, next_week, 'Đã cài đặt bổ sung đầy đủ bộ font VNI và TCVN3.'),
                ('Quên mật khẩu đăng nhập hệ thống nội bộ', 'ACC', 'nv2', 'ktv2', Ticket.Status.RESOLVED, next_week, 'Đã đặt lại mật khẩu tạm và hướng dẫn đổi mật khẩu mới.'),
                # 1 Đã đóng
                ('Thay chuột không dây phòng kinh doanh', 'PC', 'nv1', 'ktv1', Ticket.Status.CLOSED, yesterday, 'Đã cấp chuột mới và người gửi xác nhận hoạt động tốt.'),
            ]

            for title, cat_code, creator_key, tech_key, status, due_date, note in tickets_spec:
                creator = users[creator_key]
                assignee = users[tech_key] if tech_key else None

                ticket = Ticket.objects.create(
                    title=title,
                    description=f'Chi tiết sự cố: {title}.',
                    category=cats[cat_code],
                    created_by=creator,
                    assigned_to=assignee,
                    status=status,
                    due_date=due_date,
                    resolution_note=note,
                )

                TicketHistory.objects.create(
                    ticket=ticket,
                    actor=creator,
                    action='Tạo yêu cầu mới',
                    from_status='',
                    to_status=Ticket.Status.NEW,
                )

                if status != Ticket.Status.NEW and assignee:
                    TicketHistory.objects.create(
                        ticket=ticket,
                        actor=users['ql1'],
                        action='Quản lý phân công xử lý',
                        from_status=Ticket.Status.NEW,
                        to_status=Ticket.Status.ASSIGNED,
                        note=f'Giao cho: {assignee.username}',
                    )

                if status in [Ticket.Status.IN_PROGRESS, Ticket.Status.RESOLVED, Ticket.Status.CLOSED]:
                    TicketHistory.objects.create(
                        ticket=ticket,
                        actor=assignee,
                        action='Kỹ thuật viên xử lý yêu cầu',
                        from_status=Ticket.Status.ASSIGNED,
                        to_status=Ticket.Status.IN_PROGRESS,
                        note=note,
                    )

                if status in [Ticket.Status.RESOLVED, Ticket.Status.CLOSED]:
                    TicketHistory.objects.create(
                        ticket=ticket,
                        actor=assignee,
                        action='Kỹ thuật viên đã giải quyết yêu cầu',
                        from_status=Ticket.Status.IN_PROGRESS,
                        to_status=Ticket.Status.RESOLVED,
                        note=note,
                    )
                    if status == Ticket.Status.RESOLVED:
                        Notification.objects.create(
                            recipient=creator,
                            ticket=ticket,
                            message=f'Yêu cầu {ticket.code} đã được giải quyết. Vui lòng kiểm tra và xác nhận.',
                        )

                if status == Ticket.Status.CLOSED:
                    TicketHistory.objects.create(
                        ticket=ticket,
                        actor=creator,
                        action='Người gửi xác nhận đóng yêu cầu',
                        from_status=Ticket.Status.RESOLVED,
                        to_status=Ticket.Status.CLOSED,
                    )

                if status == Ticket.Status.ASSIGNED and assignee:
                    Notification.objects.create(
                        recipient=assignee,
                        ticket=ticket,
                        message=f'Bạn vừa được phân công xử lý yêu cầu {ticket.code}.',
                    )

        self.stdout.write(
            self.style.SUCCESS(
                'Đã khởi tạo xong dữ liệu demo chuẩn (5 tài khoản mật khẩu Demo@12345 và 10 phiếu mẫu 3-2-2-2-1)!'
            )
        )