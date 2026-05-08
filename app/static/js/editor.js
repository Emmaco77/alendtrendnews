/**
 * NewsHub — Article Editor
 * Handles: media upload, auto-save, content blocks
 */

document.addEventListener('DOMContentLoaded', function() {
    
    // File upload handling
    const uploadArea = document.getElementById('upload-area');
    const fileInput = document.getElementById('file-input');
    const progressDiv = document.getElementById('upload-progress');
    const progressBar = document.getElementById('progress-bar');
    const progressText = document.getElementById('progress-text');
    
    if (uploadArea && fileInput) {
        uploadArea.addEventListener('click', function() {
            fileInput.click();
        });
        
        uploadArea.addEventListener('dragover', function(e) {
            e.preventDefault();
            uploadArea.classList.add('border-blue-500', 'bg-blue-50');
        });
        
        uploadArea.addEventListener('dragleave', function() {
            uploadArea.classList.remove('border-blue-500', 'bg-blue-50');
        });
        
        uploadArea.addEventListener('drop', function(e) {
            e.preventDefault();
            uploadArea.classList.remove('border-blue-500', 'bg-blue-50');
            handleFiles(e.dataTransfer.files);
        });
        
        fileInput.addEventListener('change', function() {
            handleFiles(fileInput.files);
        });
    }
    
    function handleFiles(files) {
        for (let file of files) {
            uploadFile(file);
        }
    }
    
    function uploadFile(file) {
        const formData = new FormData();
        formData.append('file', file);
        formData.append('folder', '/');
        
        if (progressDiv) {
            progressDiv.classList.remove('hidden');
        }
        
        const xhr = new XMLHttpRequest();
        
        xhr.upload.addEventListener('progress', function(e) {
            if (e.lengthComputable) {
                const percent = Math.round((e.loaded / e.total) * 100);
                if (progressBar) progressBar.style.width = percent + '%';
                if (progressText) progressText.textContent = `Uploading: ${percent}%`;
            }
        });
        
        xhr.addEventListener('load', function() {
            if (xhr.status === 200) {
                const response = JSON.parse(xhr.responseText);
                if (response.success) {
                    // Insert image URL into a featured image field or content
                    const imageField = document.querySelector('input[name="featured_image"]');
                    if (imageField && !imageField.value) {
                        imageField.value = response.media.url;
                    }
                    
                    if (progressText) progressText.textContent = 'Upload complete!';
                    setTimeout(function() {
                        if (progressDiv) progressDiv.classList.add('hidden');
                        if (progressBar) progressBar.style.width = '0%';
                    }, 1500);
                    
                    // Reload media grid if on media page
                    if (window.location.pathname.includes('/admin/media')) {
                        setTimeout(function() { window.location.reload(); }, 1000);
                    }
                }
            } else {
                if (progressText) progressText.textContent = 'Upload failed. Try again.';
            }
        });
        
        xhr.open('POST', '/admin/media/upload', true);
        xhr.send(formData);
    }
    
    // Warn before leaving unsaved changes
    const editorForm = document.getElementById('editor-form');
    if (editorForm) {
        let formChanged = false;
        
        editorForm.addEventListener('input', function() {
            formChanged = true;
        });
        
        window.addEventListener('beforeunload', function(e) {
            if (formChanged) {
                e.preventDefault();
                e.returnValue = '';
            }
        });
        
        editorForm.addEventListener('submit', function() {
            formChanged = false;
        });
    }
    
    // Keyboard shortcuts
    document.addEventListener('keydown', function(e) {
        // Ctrl/Cmd + S to save
        if ((e.ctrlKey || e.metaKey) && e.key === 's') {
            e.preventDefault();
            const form = document.getElementById('editor-form');
            if (form) {
                const saveButton = form.querySelector('button[value="save"]');
                if (saveButton) saveButton.click();
            }
        }
    });
});