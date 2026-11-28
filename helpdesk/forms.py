from django import forms

from .models import Ticket, User


class TicketCreateForm(forms.ModelForm):
    """Biểu mẫu tạo yêu cầu hỗ trợ mới (kiểm tra chặt dữ liệu trống)."""

    class Meta:
        model = Ticket
        fields = ['title', 'category', 'description']
        widgets = {
            'title': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'VD: Không kết nối được máy in phòng kế toán',
            }),
            'category': forms.Select(attrs={'class': 'form-select'}),
            'description': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 4,
                'placeholder': 'Mô tả chi tiết sự cố và thời điểm phát sinh...',
            }),
        }

    def clean_title(self):
        title = self.cleaned_data.get('title', '').strip()
        if not title:
            raise forms.ValidationError('Vui lòng nhập tiêu đề yêu cầu.')
        return title

    def clean_description(self):
        description = self.cleaned_data.get('description', '').strip()
        if not description:
            raise forms.ValidationError('Vui lòng nhập mô tả sự cố.')
        return description


class ManagerAssignForm(forms.ModelForm):
    """Biểu mẫu dành cho Quản lý phân công kỹ thuật viên và đặt hạn xử lý."""

    class Meta:
        model = Ticket
        fields = ['assigned_to', 'due_date', 'status']
        widgets = {
            'assigned_to': forms.Select(attrs={'class': 'form-select'}),
            'due_date': forms.DateInput(
                format='%Y-%m-%d',
                attrs={'type': 'date', 'class': 'form-control'},
            ),
            'status': forms.Select(attrs={'class': 'form-select'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        # người được giao phải là Kỹ thuật viên đang hoạt động
        self.fields['assigned_to'].queryset = User.objects.filter(
            role=User.Role.TECH,
            is_active=True,
        )
        self.fields['assigned_to'].required = True
        self.fields['assigned_to'].empty_label = '-- Chọn kỹ thuật viên --'

        # Khi phiếu Mới tạo -> chỉ được chuyển sang Đã phân công
        # Khi phiếu đã Đã phân công / Đang xử lý -> Quản lý chỉ điều chỉnh người giao hoặc hạn xử lý
        if self.instance and self.instance.pk:
            if self.instance.status == Ticket.Status.NEW:
                self.fields['status'].choices = [
                    (Ticket.Status.ASSIGNED, Ticket.Status.ASSIGNED.label),
                ]
                self.initial['status'] = Ticket.Status.ASSIGNED
            else:
                self.fields['status'].choices = [
                    (self.instance.status, self.instance.get_status_display()),
                ]


class TechUpdateForm(forms.ModelForm):
    """Biểu mẫu dành cho Kỹ thuật viên được giao cập nhật tiến độ và kết quả."""

    class Meta:
        model = Ticket
        fields = ['status', 'resolution_note']
        widgets = {
            'status': forms.Select(attrs={'class': 'form-select'}),
            'resolution_note': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 3,
                'placeholder': 'Ghi nhận tiến độ hoặc kết quả đã xử lý...',
            }),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        if self.instance and self.instance.pk:
            current = self.instance.status
            if current == Ticket.Status.ASSIGNED:
                self.fields['status'].choices = [
                    (Ticket.Status.IN_PROGRESS, Ticket.Status.IN_PROGRESS.label),
                ]
                self.initial['status'] = Ticket.Status.IN_PROGRESS
            elif current == Ticket.Status.IN_PROGRESS:
                self.fields['status'].choices = [
                    (Ticket.Status.IN_PROGRESS, Ticket.Status.IN_PROGRESS.label),
                    (Ticket.Status.RESOLVED, Ticket.Status.RESOLVED.label),
                ]

    def clean(self):
        cleaned_data = super().clean()
        new_status = cleaned_data.get('status')
        note = cleaned_data.get('resolution_note', '').strip()

        # Bắt buộc nhập kết quả xử lý khi chuyển sang Đã giải quyết
        if new_status == Ticket.Status.RESOLVED and not note:
            self.add_error(
                'resolution_note',
                'Vui lòng nhập kết quả xử lý trước khi chuyển sang Đã giải quyết.',
            )
        return cleaned_data


class CreatorReviewForm(forms.Form):
    """Biểu mẫu dành cho Người gửi xác nhận đóng hoặc yêu cầu xử lý lại."""

    DECISION_CLOSE = 'close'
    DECISION_REOPEN = 'reopen'
    DECISION_CHOICES = [
        (DECISION_CLOSE, 'Xác nhận đóng yêu cầu'),
        (DECISION_REOPEN, 'Yêu cầu xử lý lại'),
    ]

    decision = forms.ChoiceField(choices=DECISION_CHOICES)
    reason = forms.CharField(
        label='Ghi chú / Lý do xử lý lại',
        required=False,
        widget=forms.Textarea(attrs={
            'class': 'form-control',
            'rows': 3,
            'placeholder': 'Bắt buộc nhập lý do nếu bạn chọn Yêu cầu xử lý lại...',
        }),
    )

    def clean(self):
        cleaned_data = super().clean()
        decision = cleaned_data.get('decision')
        reason = cleaned_data.get('reason', '').strip()

        if decision == self.DECISION_REOPEN and not reason:
            self.add_error(
                'reason',
                'Vui lòng nhập lý do khi yêu cầu xử lý lại.',
            )
        return cleaned_data