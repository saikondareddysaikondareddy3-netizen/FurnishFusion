// gallery.js - Beginner-friendly multi-image switcher for FurnishFusion product pages

document.addEventListener("DOMContentLoaded", function () {
    const mainImage = document.getElementById("mainProductImage");
    const thumbs = Array.from(document.querySelectorAll(".gallery-thumb"));
    const prevBtn = document.getElementById("galleryPrev");
    const nextBtn = document.getElementById("galleryNext");
    const counter = document.getElementById("galleryCounter");

    if (!mainImage || thumbs.length === 0) {
        return;
    }

    let currentIndex = 0;

    function showImage(index) {
        // Wrap around safely at both ends
        currentIndex = (index + thumbs.length) % thumbs.length;
        const activeThumb = thumbs[currentIndex];

        mainImage.src = activeThumb.dataset.src;
        mainImage.alt = activeThumb.dataset.alt || "Product image";

        thumbs.forEach(function (thumb, i) {
            thumb.classList.toggle("active", i === currentIndex);
        });

        if (counter) {
            counter.textContent = (currentIndex + 1) + " / " + thumbs.length;
        }
    }

    thumbs.forEach(function (thumb, index) {
        thumb.addEventListener("click", function () {
            showImage(index);
        });
    });

    if (prevBtn) {
        prevBtn.addEventListener("click", function () {
            showImage(currentIndex - 1);
        });
    }

    if (nextBtn) {
        nextBtn.addEventListener("click", function () {
            showImage(currentIndex + 1);
        });
    }

    // Allow Left/Right arrow keys to browse images
    document.addEventListener("keydown", function (event) {
        if (event.key === "ArrowLeft") {
            showImage(currentIndex - 1);
        } else if (event.key === "ArrowRight") {
            showImage(currentIndex + 1);
        }
    });

    showImage(0);
});
