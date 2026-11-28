from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from .forms import (
    CreatorReviewForm,
    ManagerAssignForm,
    TechUpdateForm,
    TicketCreateForm,
)
from .models import Category, Notification, Ticket, TicketHistory, User


def _is_manager(user):
    """Kiểm tra người dùng có quyền Quản lý (hoặc Superuser) không."""
    return user.is_superuser or user.role == User.Role.MANAGER


def _can_view_ticket(user, ticket):
    """Kiểm tra quyền xem chi tiết một yêu cầu cụ thể."""
    if _is_manager(user):
        return True
    if user.role == User.Role.TECH:
        return ticket.assigned_to == user or ticket.created_by == user
    return ticket.created_by == user


@login_required
def ticket_list(request):
    """Hiển thị danh sách yêu cầu theo phân quyền, hỗ trợ tìm kiếm và lọc."""
    tickets = Ticket.objects.select_related(
        'category', 'created_by', 'assigned_to'
    ).order_by('-created_at')

    # Áp dụng bộ lọc phân quyền trước để không lộ phiếu ngoài phạm vi
    user = request.user
    if not _is_manager(user):
        if user.role == User.Role.TECH:
            tickets = tickets.filter(Q(assigned_to=user) | Q(created_by=user))
        else:
            tickets = tickets.filter(created_by=user)

    # Đọc các điều kiện tìm kiếm và lọc từ URL (GET)
    q = request.GET.get('q', '').strip()
    selected_status = request.GET.get('status', '')
    category_param = request.GET.get('category', '')

    if q:
        tickets = tickets.filter(Q(code__icontains=q) | Q(title__icontains=q))

    if selected_status:
        tickets = tickets.filter(status=selected_status)

    selected_category = None
    if category_param.isdigit():
        selected_category = int(category_param)
        tickets = tickets.filter(category_id=selected_category)

    context = {
        'tickets': tickets,
        'categories': Category.objects.all(),
        'statuses': Ticket.Status.choices,
        'q': q,
        'selected_status': selected_status,
        'selected_category': selected_category,
    }
    return render(request, 'helpdesk/ticket_list.html', context)


@login_required
def ticket_create(request):
    """Hiển thị form tạo yêu cầu (GET) và lưu yêu cầu + lịch sử trong cùng giao dịch (POST)."""
    if request.method == 'POST':
        form = TicketCreateForm(request.POST)
        if form.is_valid():
            # Đảm bảo lưu phiếu và lưu lịch sử khởi tạo cùng thành công hoặc cùng hủy
            with transaction.atomic():
                ticket = form.save(commit=False)
                ticket.created_by = request.user
                ticket.save()

                TicketHistory.objects.create(
                    ticket=ticket,
                    actor=request.user,
                    action='Tạo yêu cầu mới',
                    from_status='',
                    to_status=ticket.status,
                )

            messages.success(request, f'Đã tạo yêu cầu {ticket.code} thành công!')
            return redirect('ticket_list')
    else:
        form = TicketCreateForm()

    return render(request, 'helpdesk/ticket_create.html', {'form': form})


@login_required
def ticket_detail(request, pk):
    """Xem chi tiết yêu cầu và thực hiện đúng thao tác chuyển trạng thái theo từng vai trò."""
    ticket = get_object_or_404(
        Ticket.objects.select_related('category', 'created_by', 'assigned_to'),
        pk=pk,
    )

    # Lớp bảo vệ 1: Chặn xem trộm phiếu ngoài phạm vi quyền
    if not _can_view_ticket(request.user, ticket):
        raise PermissionDenied('Bạn không có quyền xem yêu cầu này.')

    histories = ticket.histories.select_related('actor').order_by('-created_at')
    is_closed = ticket.status == Ticket.Status.CLOSED

    # Xác định quyền thao tác hợp lệ tại trạng thái hiện tại của phiếu
    can_creator_review = (
        ticket.status == Ticket.Status.RESOLVED
        and ticket.created_by == request.user
    )
    can_tech_update = (
        ticket.status in [Ticket.Status.ASSIGNED, Ticket.Status.IN_PROGRESS]
        and request.user.role == User.Role.TECH
        and ticket.assigned_to == request.user
    )
    can_manager_assign = (
        ticket.status in [
            Ticket.Status.NEW,
            Ticket.Status.ASSIGNED,
            Ticket.Status.IN_PROGRESS,
        ]
        and _is_manager(request.user)
    )

    review_form = None
    tech_form = None
    manager_form = None

    if request.method == 'POST':
        # Yêu cầu đã đóng bị khóa cứng, không cho cập nhật thêm
        if is_closed:
            raise PermissionDenied('Yêu cầu đã đóng, không thể cập nhật thêm.')

        # Luồng 1: Người gửi xác nhận đóng hoặc yêu cầu xử lý lại (khi phiếu Đã giải quyết)
        if can_creator_review:
            review_form = CreatorReviewForm(request.POST)
            if review_form.is_valid():
                decision = review_form.cleaned_data['decision']
                reason = review_form.cleaned_data['reason'].strip()
                old_status = ticket.status

                with transaction.atomic():
                    if decision == CreatorReviewForm.DECISION_CLOSE:
                        ticket.status = Ticket.Status.CLOSED
                        action_text = 'Người gửi xác nhận đóng yêu cầu'
                        notif_msg = f'Người gửi đã xác nhận đóng yêu cầu {ticket.code}.'
                        success_msg = f'Đã xác nhận hoàn thành và đóng yêu cầu {ticket.code}.'
                    else:
                        ticket.status = Ticket.Status.IN_PROGRESS
                        action_text = 'Người gửi yêu cầu xử lý lại'
                        notif_msg = (
                            f'Yêu cầu {ticket.code} cần xử lý lại. Lý do: {reason}'
                        )
                        success_msg = f'Đã gửi yêu cầu xử lý lại cho phiếu {ticket.code}.'

                    ticket.save(update_fields=['status'])

                    TicketHistory.objects.create(
                        ticket=ticket,
                        actor=request.user,
                        action=action_text,
                        from_status=old_status,
                        to_status=ticket.status,
                        note=reason,
                    )

                    if ticket.assigned_to and ticket.assigned_to != request.user:
                        Notification.objects.create(
                            recipient=ticket.assigned_to,
                            ticket=ticket,
                            message=notif_msg,
                        )

                messages.success(request, success_msg)
                return redirect('ticket_detail', pk=ticket.pk)

        # Luồng 2: Kỹ thuật viên được giao bắt đầu xử lý hoặc ghi kết quả Đã giải quyết
        elif can_tech_update:
            old_status = ticket.status
            old_note = ticket.resolution_note
            tech_form = TechUpdateForm(request.POST, instance=ticket)

            if tech_form.is_valid():
                with transaction.atomic():
                    updated_ticket = tech_form.save()

                    if (
                        old_status != updated_ticket.status
                        or old_note != updated_ticket.resolution_note
                    ):
                        if (
                            old_status == Ticket.Status.ASSIGNED
                            and updated_ticket.status == Ticket.Status.IN_PROGRESS
                        ):
                            action_text = 'Kỹ thuật viên bắt đầu xử lý'
                        elif updated_ticket.status == Ticket.Status.RESOLVED:
                            action_text = 'Kỹ thuật viên đã giải quyết yêu cầu'
                        else:
                            action_text = 'Cập nhật tiến độ xử lý'

                        TicketHistory.objects.create(
                            ticket=updated_ticket,
                            actor=request.user,
                            action=action_text,
                            from_status=old_status,
                            to_status=updated_ticket.status,
                            note=updated_ticket.resolution_note,
                        )

                    if (
                        old_status != updated_ticket.status
                        and updated_ticket.created_by != request.user
                    ):
                        if updated_ticket.status == Ticket.Status.RESOLVED:
                            msg = (
                                f'Yêu cầu {updated_ticket.code} đã được giải quyết. '
                                'Vui lòng kiểm tra và xác nhận.'
                            )
                        else:
                            msg = (
                                f'Yêu cầu {updated_ticket.code} đã chuyển sang trạng thái '
                                f'"{updated_ticket.get_status_display()}".'
                            )
                        Notification.objects.create(
                            recipient=updated_ticket.created_by,
                            ticket=updated_ticket,
                            message=msg,
                        )

                messages.success(request, f'Đã cập nhật tiến độ yêu cầu {updated_ticket.code}!')
                return redirect('ticket_detail', pk=ticket.pk)

        # Luồng 3: Quản lý phân công kỹ thuật viên và đặt hạn xử lý
        elif can_manager_assign:
            old_status = ticket.status
            old_assignee = ticket.assigned_to
            old_due_date = ticket.due_date
            manager_form = ManagerAssignForm(request.POST, instance=ticket)

            if manager_form.is_valid():
                with transaction.atomic():
                    updated_ticket = manager_form.save()

                    has_changes = (
                        old_status != updated_ticket.status
                        or old_assignee != updated_ticket.assigned_to
                        or old_due_date != updated_ticket.due_date
                    )
                    if has_changes:
                        if old_status == Ticket.Status.NEW:
                            action_text = 'Quản lý phân công xử lý'
                        else:
                            action_text = 'Quản lý cập nhật phân công / hạn xử lý'

                        note_text = f'Giao cho: {updated_ticket.assigned_to.username}'
                        if updated_ticket.due_date:
                            due_str = updated_ticket.due_date.strftime('%d/%m/%Y')
                            note_text = f'{note_text} | Hạn xử lý: {due_str}'

                        TicketHistory.objects.create(
                            ticket=updated_ticket,
                            actor=request.user,
                            action=action_text,
                            from_status=old_status,
                            to_status=updated_ticket.status,
                            note=note_text,
                        )

                    if (
                        updated_ticket.assigned_to
                        and old_assignee != updated_ticket.assigned_to
                    ):
                        Notification.objects.create(
                            recipient=updated_ticket.assigned_to,
                            ticket=updated_ticket,
                            message=(
                                f'Bạn vừa được phân công xử lý yêu cầu '
                                f'{updated_ticket.code}.'
                            ),
                        )

                    if (
                        old_status != updated_ticket.status
                        and updated_ticket.created_by != request.user
                    ):
                        Notification.objects.create(
                            recipient=updated_ticket.created_by,
                            ticket=updated_ticket,
                            message=(
                                f'Yêu cầu {updated_ticket.code} đã được phân công cho '
                                f'{updated_ticket.assigned_to.username}.'
                            ),
                        )

                messages.success(request, f'Đã lưu phân công yêu cầu {updated_ticket.code}!')
                return redirect('ticket_detail', pk=ticket.pk)

        else:
            raise PermissionDenied('Bạn không có quyền cập nhật yêu cầu ở trạng thái này.')

    else:
        if can_creator_review:
            review_form = CreatorReviewForm()
        elif can_tech_update:
            tech_form = TechUpdateForm(instance=ticket)
        elif can_manager_assign:
            manager_form = ManagerAssignForm(instance=ticket)

    context = {
        'ticket': ticket,
        'histories': histories,
        'is_closed': is_closed,
        'review_form': review_form,
        'tech_form': tech_form,
        'manager_form': manager_form,
    }
    return render(request, 'helpdesk/ticket_detail.html', context)


@login_required
def notification_list(request):
    """Hiển thị danh sách thông báo của riêng tài khoản đang đăng nhập."""
    notifications = (
        Notification.objects.filter(recipient=request.user)
        .select_related('ticket')
        .order_by('-created_at')
    )
    return render(
        request,
        'helpdesk/notification_list.html',
        {'notifications': notifications},
    )


@login_required
def notification_read(request, pk):
    """Đánh dấu 1 thông báo là đã đọc rồi chuyển thẳng sang trang chi tiết yêu cầu."""
    notification = get_object_or_404(
        Notification,
        pk=pk,
        recipient=request.user,
    )
    if not notification.is_read:
        notification.is_read = True
        notification.save(update_fields=['is_read'])

    return redirect('ticket_detail', pk=notification.ticket_id)


@login_required
@require_POST
def notification_mark_all_read(request):
    """Đánh dấu toàn bộ thông báo chưa đọc của người dùng hiện tại thành đã đọc."""
    Notification.objects.filter(
        recipient=request.user,
        is_read=False,
    ).update(is_read=True)

    messages.success(request, 'Đã đánh dấu tất cả thông báo là đã đọc.')
    return redirect('notification_list')


@login_required
def dashboard(request):
    """Trang thống kê tổng quan hệ thống (chỉ dành cho Quản lý / Superuser)."""
    if not _is_manager(request.user):
        raise PermissionDenied('Chỉ Quản lý mới có quyền xem trang thống kê.')

    stats = Ticket.objects.aggregate(
        total=Count('id'),
        new=Count('id', filter=Q(status=Ticket.Status.NEW)),
        in_progress=Count(
            'id',
            filter=Q(status__in=[Ticket.Status.ASSIGNED, Ticket.Status.IN_PROGRESS]),
        ),
        done=Count(
            'id',
            filter=Q(status__in=[Ticket.Status.RESOLVED, Ticket.Status.CLOSED]),
        ),
    )

    by_category = Category.objects.annotate(
        ticket_count=Count('tickets')
    ).order_by('-ticket_count')

    by_tech = (
        User.objects.filter(role__in=[User.Role.TECH, User.Role.MANAGER])
        .annotate(
            total_assigned=Count('assigned_tickets'),
            open_assigned=Count(
                'assigned_tickets',
                filter=Q(
                    assigned_tickets__status__in=[
                        Ticket.Status.ASSIGNED,
                        Ticket.Status.IN_PROGRESS,
                    ]
                ),
            ),
            done_assigned=Count(
                'assigned_tickets',
                filter=Q(
                    assigned_tickets__status__in=[
                        Ticket.Status.RESOLVED,
                        Ticket.Status.CLOSED,
                    ]
                ),
            ),
        )
        .order_by('-open_assigned', '-total_assigned')
    )

    today = timezone.localdate()
    overdue_tickets = (
        Ticket.objects.select_related('category', 'assigned_to')
        .filter(due_date__lt=today)
        .exclude(status__in=[Ticket.Status.RESOLVED, Ticket.Status.CLOSED])
        .order_by('due_date')
    )

    context = {
        'stats': stats,
        'by_category': by_category,
        'by_tech': by_tech,
        'overdue_tickets': overdue_tickets,
        'today': today,
    }
    return render(request, 'helpdesk/dashboard.html', context)