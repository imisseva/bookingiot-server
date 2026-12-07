/**
 * SpaceBook IoT - Mobile Guided 3-Angle Face ID Scanner (Front -> Left -> Right)
 */

(function () {
    var configEl = document.getElementById('mobileConfig');
    if (!configEl) return;

    var submitUrl = configEl.getAttribute('data-submit-url');
    var checkUrl = configEl.getAttribute('data-check-url');

    var STEPS = [
        {
            key: 'front',
            label: 'Chính diện',
            title: 'Bước 1/3: Nhìn thẳng vào Camera',
            sub: 'Giữ khuôn mặt nằm gọn trong khung và đủ ánh sáng'
        },
        {
            key: 'left',
            label: 'Quay trái (~25°)',
            title: 'Bước 2/3: Quay mặt sang TRÁI (~25°)',
            sub: 'Quay đầu nhẹ sang trái để thấy rõ góc nghiêng'
        },
        {
            key: 'right',
            label: 'Quay phải (~25°)',
            title: 'Bước 3/3: Quay mặt sang PHẢI (~25°)',
            sub: 'Quay đầu nhẹ sang phải đối xứng với bước trước'
        }
    ];

    var currentIndex = 0;
    var capturedBlobs = { front: null, left: null, right: null };
    var capturedUrls = { front: null, left: null, right: null };
    var verifiedYaw = { front: null, left: null, right: null };
    var streamRef = null;
    var useLiveCamera = false;

    var videoEl = document.getElementById('liveVideo');
    var previewImg = document.getElementById('capturedPreview');
    var nativePlaceholder = document.getElementById('nativeCameraPlaceholder');
    var ovalOverlay = document.getElementById('ovalOverlay');
    var guideTitle = document.getElementById('guideTitle');
    var guideSub = document.getElementById('guideSub');
    var stepFeedback = document.getElementById('stepFeedback');

    var btnCaptureLive = document.getElementById('btnCaptureLive');
    var btnCaptureLiveLabel = document.getElementById('btnCaptureLiveLabel');
    var btnCaptureNative = document.getElementById('btnCaptureNative');
    var btnCaptureNativeLabel = document.getElementById('btnCaptureNativeLabel');
    var nativeFileInput = document.getElementById('nativeFileInput');
    var btnRetakeStep = document.getElementById('btnRetakeStep');
    var btnToggleCameraMode = document.getElementById('btnToggleCameraMode');
    var btnSubmitAll = document.getElementById('btnSubmitAll');
    var mobileSuccessCard = document.getElementById('mobileSuccessCard');
    var mobileSuccessDetail = document.getElementById('mobileSuccessDetail');

    function showFeedback(message, type) {
        if (!stepFeedback) return;
        if (!message) {
            stepFeedback.classList.add('d-none');
            return;
        }
        stepFeedback.className = 'alert py-2 px-3 small mb-3 alert-' + (type || 'info');
        stepFeedback.textContent = message;
        stepFeedback.classList.remove('d-none');
    }

    function updateStepUI() {
        var step = STEPS[currentIndex];
        guideTitle.textContent = step.title;
        guideSub.textContent = step.sub;
        btnCaptureLiveLabel.textContent = 'Chụp ảnh ' + step.label;
        btnCaptureNativeLabel.textContent = 'Mở Camera chụp ' + step.label;

        STEPS.forEach(function (s, idx) {
            var cap = s.key.charAt(0).toUpperCase() + s.key.slice(1);
            var pill = document.getElementById('stepPill' + cap);
            var card = document.getElementById('thumbCard' + cap);
            if (pill) {
                pill.classList.remove('active', 'done');
                if (idx === currentIndex) pill.classList.add('active');
                else if (capturedBlobs[s.key]) pill.classList.add('done');
            }
            if (card) {
                card.classList.toggle('active', idx === currentIndex);
            }
        });

        var hasImage = Boolean(capturedBlobs[step.key]);
        if (hasImage && capturedUrls[step.key]) {
            previewImg.src = capturedUrls[step.key];
            previewImg.classList.remove('d-none');
            videoEl.classList.add('d-none');
            ovalOverlay.classList.add('d-none');
            nativePlaceholder.classList.add('d-none');
            btnRetakeStep.classList.remove('d-none');
            btnCaptureLive.classList.add('d-none');
            btnCaptureNative.classList.add('d-none');
        } else {
            previewImg.classList.add('d-none');
            btnRetakeStep.classList.add('d-none');
            if (useLiveCamera && streamRef) {
                videoEl.classList.remove('d-none');
                ovalOverlay.classList.remove('d-none');
                nativePlaceholder.classList.add('d-none');
                btnCaptureLive.classList.remove('d-none');
                btnCaptureNative.classList.add('d-none');
            } else {
                videoEl.classList.add('d-none');
                ovalOverlay.classList.add('d-none');
                nativePlaceholder.classList.remove('d-none');
                btnCaptureLive.classList.add('d-none');
                btnCaptureNative.classList.remove('d-none');
            }
        }

        var allReady = Boolean(capturedBlobs.front && capturedBlobs.left && capturedBlobs.right);
        btnSubmitAll.classList.toggle('d-none', !allReady);
    }

    function setThumbPreview(stepKey, url, badgeText, isOk) {
        var cap = stepKey.charAt(0).toUpperCase() + stepKey.slice(1);
        var box = document.getElementById('thumbBox' + cap);
        var badge = document.getElementById('thumbBadge' + cap);
        if (box && url) {
            box.innerHTML = '<img src="' + url + '" alt="' + stepKey + '">';
        }
        if (badge) {
            badge.textContent = badgeText;
            badge.className = isOk ? 'text-success fw-semibold' : 'text-warning-emphasis fw-semibold';
        }
    }

    function downscaleImageToJpegBlob(fileOrVideo, isVideo) {
        return new Promise(function (resolve, reject) {
            var canvas = document.createElement('canvas');
            var maxDim = 1024;

            function drawAndExport(srcW, srcH, drawFn) {
                var scale = Math.min(1, maxDim / Math.max(srcW, srcH));
                canvas.width = Math.max(1, Math.round(srcW * scale));
                canvas.height = Math.max(1, Math.round(srcH * scale));
                var ctx = canvas.getContext('2d');
                drawFn(ctx, canvas.width, canvas.height);
                canvas.toBlob(function (blob) {
                    if (blob) resolve(blob);
                    else reject(new Error('Không thể xử lý ảnh từ camera.'));
                }, 'image/jpeg', 0.9);
            }

            if (isVideo) {
                var vw = fileOrVideo.videoWidth || 720;
                var vh = fileOrVideo.videoHeight || 960;
                drawAndExport(vw, vh, function (ctx, w, h) {
                    // Lật gương lại cho đúng chiều tự nhiên khi xuất file từ camera selfie
                    ctx.translate(w, 0);
                    ctx.scale(-1, 1);
                    ctx.drawImage(fileOrVideo, 0, 0, w, h);
                });
            } else {
                var img = new Image();
                var objUrl = URL.createObjectURL(fileOrVideo);
                img.onload = function () {
                    URL.revokeObjectURL(objUrl);
                    drawAndExport(img.naturalWidth || img.width, img.naturalHeight || img.height, function (ctx, w, h) {
                        ctx.drawImage(img, 0, 0, w, h);
                    });
                };
                img.onerror = function () {
                    URL.revokeObjectURL(objUrl);
                    resolve(fileOrVideo);
                };
                img.src = objUrl;
            }
        });
    }

    function verifyStepPose(stepKey, blob) {
        var fd = new FormData();
        fd.append('step', stepKey);
        fd.append('image', blob, stepKey + '.jpg');
        if (stepKey === 'right' && verifiedYaw.left !== null) {
            fd.append('left_yaw', String(verifiedYaw.left));
        }

        showFeedback('Đang kiểm tra góc khuôn mặt ' + STEPS[currentIndex].label + '...', 'info');

        return fetch(checkUrl, { method: 'POST', body: fd })
            .then(function (r) { return r.json().then(function (d) { return { ok: r.ok, data: d }; }); })
            .then(function (res) {
                var previewUrl = URL.createObjectURL(blob);
                if (capturedUrls[stepKey]) {
                    try { URL.revokeObjectURL(capturedUrls[stepKey]); } catch (e) {}
                }
                capturedUrls[stepKey] = previewUrl;
                capturedBlobs[stepKey] = blob;

                if (res.ok && res.data && res.data.ok) {
                    verifiedYaw[stepKey] = res.data.yaw;
                    setThumbPreview(stepKey, previewUrl, 'Đạt (' + res.data.yaw + '°)', true);
                    showFeedback(res.data.message || 'Góc mặt đạt chuẩn!', 'success');

                    // Tự động chuyển sang bước kế tiếp còn trống
                    var nextIdx = STEPS.findIndex(function (s) { return !capturedBlobs[s.key]; });
                    if (nextIdx !== -1) {
                        currentIndex = nextIdx;
                    }
                } else {
                    verifiedYaw[stepKey] = null;
                    setThumbPreview(stepKey, previewUrl, 'Cần chụp lại', false);
                    showFeedback((res.data && res.data.error) || 'Ảnh chưa đạt góc chuẩn, vui lòng chụp lại bước này.', 'danger');
                }
                updateStepUI();
            })
            .catch(function () {
                // Nếu mạng chậm ở bước check-pose, vẫn giữ ảnh để kiểm tra khi bấm Gửi
                var previewUrl = URL.createObjectURL(blob);
                capturedUrls[stepKey] = previewUrl;
                capturedBlobs[stepKey] = blob;
                setThumbPreview(stepKey, previewUrl, 'Đã chụp', true);
                showFeedback('Đã lưu ảnh tạm thời. Hãy tiếp tục bước kế tiếp.', 'warning');
                var nextIdx = STEPS.findIndex(function (s) { return !capturedBlobs[s.key]; });
                if (nextIdx !== -1) currentIndex = nextIdx;
                updateStepUI();
            });
    }

    function startLiveCameraIfSupported() {
        if (!window.isSecureContext || !navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
            useLiveCamera = false;
            updateStepUI();
            return;
        }
        navigator.mediaDevices.getUserMedia({
            video: { facingMode: 'user', width: { ideal: 720 }, height: { ideal: 960 } },
            audio: false
        }).then(function (stream) {
            streamRef = stream;
            videoEl.srcObject = stream;
            useLiveCamera = true;
            btnToggleCameraMode.classList.remove('d-none');
            updateStepUI();
        }).catch(function () {
            useLiveCamera = false;
            updateStepUI();
        });
    }

    btnCaptureLive.addEventListener('click', function () {
        if (!streamRef) return;
        var stepKey = STEPS[currentIndex].key;
        btnCaptureLive.disabled = true;
        downscaleImageToJpegBlob(videoEl, true).then(function (blob) {
            return verifyStepPose(stepKey, blob);
        }).finally(function () {
            btnCaptureLive.disabled = false;
        });
    });

    nativeFileInput.addEventListener('change', function (e) {
        var file = (e.target.files || [])[0];
        nativeFileInput.value = '';
        if (!file) return;
        var stepKey = STEPS[currentIndex].key;
        downscaleImageToJpegBlob(file, false).then(function (blob) {
            return verifyStepPose(stepKey, blob);
        });
    });

    btnRetakeStep.addEventListener('click', function () {
        var stepKey = STEPS[currentIndex].key;
        capturedBlobs[stepKey] = null;
        verifiedYaw[stepKey] = null;
        showFeedback('', 'info');
        updateStepUI();
    });

    btnToggleCameraMode.addEventListener('click', function () {
        useLiveCamera = !useLiveCamera;
        btnToggleCameraMode.textContent = useLiveCamera ? 'Dùng Camera điện thoại' : 'Bật Live Camera trên web';
        updateStepUI();
    });

    document.querySelectorAll('[data-step]').forEach(function (el) {
        el.addEventListener('click', function () {
            var targetKey = el.getAttribute('data-step');
            var idx = STEPS.findIndex(function (s) { return s.key === targetKey; });
            if (idx !== -1) {
                currentIndex = idx;
                showFeedback('', 'info');
                updateStepUI();
            }
        });
    });

    btnSubmitAll.addEventListener('click', function () {
        if (!capturedBlobs.front || !capturedBlobs.left || !capturedBlobs.right) {
            showFeedback('Vui lòng chụp đủ cả 3 góc mặt trước khi gửi.', 'danger');
            return;
        }
        btnSubmitAll.disabled = true;
        btnSubmitAll.innerHTML = '<span class="spinner-border spinner-border-sm me-2"></span>Đang xác thực Face ID...';
        showFeedback('Đang xác thực 3 góc mặt và lưu hồ sơ Face ID...', 'info');

        var fd = new FormData();
        fd.append('face_front', capturedBlobs.front, 'front.jpg');
        fd.append('face_left', capturedBlobs.left, 'left.jpg');
        fd.append('face_right', capturedBlobs.right, 'right.jpg');

        fetch(submitUrl, { method: 'POST', body: fd })
            .then(function (r) { return r.json().then(function (d) { return { ok: r.ok, data: d }; }); })
            .then(function (res) {
                if (res.ok && res.data && res.data.ok) {
                    if (streamRef) {
                        streamRef.getTracks().forEach(function (t) { t.stop(); });
                    }
                    document.getElementById('cameraStage').classList.add('d-none');
                    btnSubmitAll.classList.add('d-none');
                    btnRetakeStep.classList.add('d-none');
                    btnCaptureLive.classList.add('d-none');
                    btnCaptureNative.classList.add('d-none');
                    btnToggleCameraMode.classList.add('d-none');
                    showFeedback('', 'info');
                    mobileSuccessDetail.textContent = res.data.message || 'Đã lưu hồ sơ khuôn mặt 3 góc thành công.';
                    mobileSuccessCard.classList.remove('d-none');
                } else {
                    showFeedback((res.data && res.data.error) || 'Không thể lưu Face ID. Vui lòng chụp lại góc chưa đạt.', 'danger');
                    btnSubmitAll.disabled = false;
                    btnSubmitAll.innerHTML = '<i class="bi bi-cloud-check-fill me-2"></i>Hoàn tất &amp; Lưu Face ID';
                }
            })
            .catch(function (err) {
                showFeedback('Lỗi kết nối tới server: ' + err, 'danger');
                btnSubmitAll.disabled = false;
                btnSubmitAll.innerHTML = '<i class="bi bi-cloud-check-fill me-2"></i>Hoàn tất &amp; Lưu Face ID';
            });
    });

    startLiveCameraIfSupported();
})();
