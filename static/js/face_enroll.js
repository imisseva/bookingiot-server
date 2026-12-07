/**
 * SpaceBook IoT - 3-Angle Face Upload Preview, Re-enroll Toggle + Mobile QR Session Polling
 */

document.addEventListener('DOMContentLoaded', function () {
    // =========================================================================
    // 1. Nút Bật/Tắt khung "Cập nhật lại Face ID" (khi đã có Face ID)
    // =========================================================================
    var btnToggleReenroll = document.getElementById('btnToggleReenroll');
    var btnToggleReenrollLabel = document.getElementById('btnToggleReenrollLabel');
    var reenrollSection = document.getElementById('reenrollSection');
    var collapsedBackBar = document.getElementById('collapsedBackBar');

    if (btnToggleReenroll && reenrollSection) {
        btnToggleReenroll.addEventListener('click', function () {
            var isHidden = reenrollSection.classList.toggle('d-none');
            if (btnToggleReenrollLabel) {
                btnToggleReenrollLabel.textContent = isHidden ? 'Cập nhật lại Face ID' : 'Ẩn khung cập nhật';
            }
            if (collapsedBackBar) {
                collapsedBackBar.classList.toggle('d-none', !isHidden);
            }
            if (!isHidden) {
                reenrollSection.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
            }
        });
    }

    // =========================================================================
    // 2. Xem trước 3 ảnh góc mặt tải lên từ máy
    // =========================================================================
    var slots = [
        { inputId: 'faceFrontInput', previewId: 'previewFront', placeholderId: 'placeholderFront' },
        { inputId: 'faceLeftInput', previewId: 'previewLeft', placeholderId: 'placeholderLeft' },
        { inputId: 'faceRightInput', previewId: 'previewRight', placeholderId: 'placeholderRight' }
    ];

    slots.forEach(function (slot) {
        var inputEl = document.getElementById(slot.inputId);
        var previewEl = document.getElementById(slot.previewId);
        var placeholderEl = document.getElementById(slot.placeholderId);

        if (!inputEl || !previewEl) return;

        inputEl.addEventListener('change', function (e) {
            var file = (e.target.files || [])[0];
            if (!file) {
                previewEl.classList.add('d-none');
                previewEl.src = '';
                if (placeholderEl) placeholderEl.classList.remove('d-none');
                return;
            }
            var reader = new FileReader();
            reader.onload = function (evt) {
                previewEl.src = evt.target.result;
                previewEl.classList.remove('d-none');
                if (placeholderEl) placeholderEl.classList.add('d-none');
            };
            reader.readAsDataURL(file);
        });
    });

    // =========================================================================
    // 3. Mobile QR Enrollment Panel
    // =========================================================================
    var cfgEl = document.getElementById('faceEnrollConfig');
    var btnShowQr = document.getElementById('btnShowQrEnroll');
    var qrPanel = document.getElementById('qrEnrollPanel');
    var qrCodeBox = document.getElementById('qrCodeBox');
    var qrStatusBadge = document.getElementById('qrStatusBadge');
    var qrBaseOriginInput = document.getElementById('qrBaseOriginInput');
    var btnApplyQrOrigin = document.getElementById('btnApplyQrOrigin');
    var btnCopyQrLink = document.getElementById('btnCopyQrLink');
    var qrLocalhostHint = document.getElementById('qrLocalhostHint');
    var qrTargetLink = document.getElementById('qrTargetLink');

    if (!cfgEl || !btnShowQr || !qrPanel) return;

    var qrCreateUrl = cfgEl.getAttribute('data-qr-create-url');
    var targetUserId = cfgEl.getAttribute('data-target-user-id') || '';
    var activeMobilePath = '';
    var activeStatusUrl = '';
    var pollTimer = null;

    function getCsrfToken() {
        var input = document.querySelector('input[name="csrfmiddlewaretoken"]');
        if (input && input.value) return input.value;
        var match = document.cookie.split('; ').find(function (r) { return r.startsWith('csrftoken='); });
        return match ? match.split('=')[1] : '';
    }

    function getInitialOrigin() {
        var currentHost = window.location.hostname;
        var isLocal = currentHost === 'localhost' || currentHost === '127.0.0.1';
        try {
            var saved = localStorage.getItem('sb_qr_base_url');
            if (saved && (!isLocal || saved.indexOf('localhost') === -1)) {
                return saved.replace(/\/+$/, '');
            }
        } catch (e) { }
        return window.location.origin.replace(/\/+$/, '');
    }

    function renderQrForCurrentOrigin(normalizeInput) {
        if (!activeMobilePath) return;
        var rawVal = (qrBaseOriginInput.value || '').trim();
        if (!rawVal) {
            if (!normalizeInput) return;
            rawVal = window.location.origin;
        }
        var baseOrigin = rawVal.replace(/\/+$/, '');
        if (!/^https?:\/\//i.test(baseOrigin)) {
            if (!normalizeInput) return;
            baseOrigin = 'http://' + baseOrigin;
            qrBaseOriginInput.value = baseOrigin;
        }
        try {
            localStorage.setItem('sb_qr_base_url', baseOrigin);
        } catch (e) { }

        var isLocalhost = /\/\/(localhost|127\.0\.0\.1)(:|\/|$)/i.test(baseOrigin);
        if (qrLocalhostHint) {
            qrLocalhostHint.classList.toggle('d-none', !isLocalhost);
        }

        var fullUrl = baseOrigin + activeMobilePath;
        if (qrTargetLink) {
            qrTargetLink.href = fullUrl;
            qrTargetLink.textContent = fullUrl;
        }

        if (typeof window.qrcode === 'function') {
            var qr = window.qrcode(0, 'M');
            qr.addData(fullUrl);
            qr.make();
            qrCodeBox.innerHTML = qr.createSvgTag({ cellSize: 5, margin: 2, scalable: true });
            var svg = qrCodeBox.querySelector('svg');
            if (svg) {
                svg.style.width = '180px';
                svg.style.height = '180px';
            }
        } else {
            qrCodeBox.innerHTML = '<div class="small text-muted p-2">Không tải được thư viện QR. Mở trực tiếp đường dẫn bên cạnh.</div>';
        }
    }

    function startPollingStatus() {
        if (pollTimer) clearInterval(pollTimer);
        if (!activeStatusUrl) return;

        pollTimer = setInterval(function () {
            fetch(activeStatusUrl, { credentials: 'same-origin' })
                .then(function (r) { return r.json(); })
                .then(function (data) {
                    if (data.status === 'completed') {
                        clearInterval(pollTimer);
                        pollTimer = null;
                        qrStatusBadge.className = 'badge bg-success-subtle text-success border border-success-subtle rounded-pill px-3 py-1';
                        qrStatusBadge.innerHTML = '<i class="bi bi-check-circle-fill me-1"></i>Đã cập nhật đủ 3 góc mặt từ điện thoại!';
                        setTimeout(function () {
                            window.location.href = window.location.pathname;
                        }, 1200);
                    } else if (data.status === 'expired') {
                        clearInterval(pollTimer);
                        pollTimer = null;
                        qrStatusBadge.className = 'badge bg-danger-subtle text-danger border border-danger-subtle rounded-pill px-3 py-1';
                        qrStatusBadge.textContent = 'Mã QR đã hết hạn — bấm Tạo mã QR mới';
                    }
                })
                .catch(function () { });
        }, 2500);
    }

    btnShowQr.addEventListener('click', function () {
        qrPanel.classList.remove('d-none');
        btnShowQr.disabled = true;
        qrStatusBadge.className = 'badge bg-warning-subtle text-warning-emphasis border border-warning-subtle rounded-pill px-2.5 py-1';
        qrStatusBadge.innerHTML = '<span class="spinner-grow spinner-grow-sm me-1" style="width: 0.55rem; height: 0.55rem;"></span>Đang chờ điện thoại quét...';

        var formBody = new URLSearchParams();
        if (targetUserId) {
            formBody.append('target_user_id', targetUserId);
        }

        fetch(qrCreateUrl, {
            method: 'POST',
            headers: {
                'X-CSRFToken': getCsrfToken(),
                'X-Requested-With': 'XMLHttpRequest',
                'Content-Type': 'application/x-www-form-urlencoded;charset=UTF-8'
            },
            body: formBody.toString(),
            credentials: 'same-origin'
        })
            .then(function (r) { return r.json(); })
            .then(function (data) {
                if (!data.ok) return;
                activeMobilePath = data.mobile_path;
                activeStatusUrl = data.status_path;
                if (!qrBaseOriginInput.value) {
                    qrBaseOriginInput.value = getInitialOrigin();
                }
                renderQrForCurrentOrigin(true);
                startPollingStatus();
            })
            .finally(function () {
                btnShowQr.disabled = false;
                btnShowQr.innerHTML = '<i class="bi bi-arrow-clockwise me-1"></i> Tạo lại mã QR';
            });
    });

    if (btnApplyQrOrigin) {
        btnApplyQrOrigin.addEventListener('click', function () {
            renderQrForCurrentOrigin(true);
        });
    }

    if (qrBaseOriginInput) {
        qrBaseOriginInput.addEventListener('input', function () {
            renderQrForCurrentOrigin(false);
        });
        qrBaseOriginInput.addEventListener('change', function () {
            renderQrForCurrentOrigin(true);
        });
        qrBaseOriginInput.addEventListener('keydown', function (e) {
            if (e.key === 'Enter') {
                e.preventDefault();
                renderQrForCurrentOrigin(true);
            }
        });
    }

    if (btnCopyQrLink && qrTargetLink) {
        btnCopyQrLink.addEventListener('click', function () {
            if (!qrTargetLink.href) return;
            navigator.clipboard.writeText(qrTargetLink.href).then(function () {
                btnCopyQrLink.innerHTML = '<i class="bi bi-check2 text-success"></i>';
                setTimeout(function () {
                    btnCopyQrLink.innerHTML = '<i class="bi bi-clipboard"></i>';
                }, 1500);
            }).catch(function () { });
        });
    }
});
