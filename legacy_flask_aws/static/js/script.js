// script.js - FurnishFusion Frontend API Integration
// Connects search/category filters, cart API actions, order status updates,
// order cancellation, SNS notification refresh, and cloud mode indicator.

(function () {
    function showToast(message, type) {
        let holder = document.getElementById("ffToastHolder");
        if (!holder) {
            holder = document.createElement("div");
            holder.id = "ffToastHolder";
            holder.className = "toast-holder";
            document.body.appendChild(holder);
        }

        const toast = document.createElement("div");
        toast.className = "toast toast-" + (type || "info");
        toast.textContent = message;
        holder.appendChild(toast);

        setTimeout(function () {
            toast.style.opacity = "0";
            setTimeout(function () {
                toast.remove();
            }, 250);
        }, 3200);
    }

    function escapeHtml(str) {
        return String(str || "")
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;")
            .replace(/'/g, "&#39;");
    }

    // 1. Live Product Search & Category Filter (index.html)
    function initProductFilters() {
        const searchInput = document.getElementById("productSearchInput");
        const categorySelect = document.getElementById("productCategorySelect");
        const productList = document.getElementById("productList");
        const filterStatus = document.getElementById("filterStatus");

        if (!productList || (!searchInput && !categorySelect)) {
            return;
        }

        let timer = null;

        async function loadProducts() {
            const q = searchInput ? searchInput.value.trim() : "";
            const category = categorySelect ? categorySelect.value : "All";
            const params = new URLSearchParams();
            if (q) params.set("q", q);
            if (category && category !== "All") params.set("category", category);

            if (filterStatus) {
                filterStatus.textContent = "Loading furniture...";
            }

            try {
                const res = await fetch("/api/products?" + params.toString());
                const data = await res.json();
                if (!res.ok || !data.success) {
                    throw new Error(data.error || "Could not load products.");
                }

                renderProducts(data.products || []);
                if (filterStatus) {
                    filterStatus.textContent =
                        "Showing " + data.count + " furniture item" + (data.count === 1 ? "" : "s");
                }
            } catch (err) {
                if (filterStatus) {
                    filterStatus.textContent = err.message || "Error loading products.";
                }
            }
        }

        function renderProducts(products) {
            const loadMoreWrap = document.getElementById("loadMoreWrap");
            if (loadMoreWrap) {
                loadMoreWrap.style.display = "none";
            }

            if (!products.length) {
                productList.innerHTML =
                    '<div class="card" style="max-width:460px; margin:12px auto;">' +
                    "<h3>No matching furniture found</h3>" +
                    '<p style="color:#6c625b; margin-top:6px;">Try a different search keyword or category.</p>' +
                    "</div>";
                return;
            }

            productList.innerHTML = products
                .map(function (p) {
                    const images = p.images && p.images.length ? p.images : [p.image || ""];
                    const mainImg = images[0] || "";
                    const formattedPrice = Number(p.price || 0).toLocaleString("en-IN");
                    return (
                        '<div class="product">' +
                        '<a class="img-wrap" href="/product/' + encodeURIComponent(p.product_id) + '">' +
                        '<img src="' + escapeHtml(mainImg) + '" alt="' + escapeHtml(p.name) + '" loading="lazy">' +
                        '<span class="photo-count">' + images.length + " Photos</span>" +
                        "</a>" +
                        '<span class="cat-pill">' + escapeHtml(p.category || "Furniture") + "</span>" +
                        '<h3><a href="/product/' + encodeURIComponent(p.product_id) + '">' +
                        escapeHtml(p.name) + "</a></h3>" +
                        '<p class="price">₹' + formattedPrice + "</p>" +
                        '<p class="description">' + escapeHtml(p.description || "") + "</p>" +
                        '<div class="product-actions" style="flex-wrap:wrap;">' +
                        '<a class="details-link" href="/product/' + encodeURIComponent(p.product_id) + '">Details</a>' +
                        '<form action="/add_to_cart" method="POST">' +
                        '<input type="hidden" name="product_id" value="' + escapeHtml(p.product_id) + '">' +
                        '<button type="submit">Add to Cart</button>' +
                        "</form>" +
                        '<form action="/buy_now" method="POST">' +
                        '<input type="hidden" name="product_id" value="' + escapeHtml(p.product_id) + '">' +
                        '<input type="hidden" name="quantity" value="1">' +
                        '<button type="submit" style="background:#24352b;">Buy Now</button>' +
                        "</form>" +
                        "</div>" +
                        "</div>"
                    );
                })
                .join("");
        }

        // Load More pagination for initial 50-product grid
        const loadMoreBtn = document.getElementById("loadMoreBtn");
        if (loadMoreBtn) {
            loadMoreBtn.addEventListener("click", function () {
                const hidden = Array.from(productList.querySelectorAll(".product-hidden"));
                const batch = hidden.slice(0, 12);
                batch.forEach(function (card) {
                    card.style.display = "flex";
                    card.classList.remove("product-hidden");
                });
                const remaining = hidden.length - batch.length;
                if (remaining > 0) {
                    loadMoreBtn.textContent = "Load More Furniture (" + remaining + " remaining)";
                } else {
                    const wrap = document.getElementById("loadMoreWrap");
                    if (wrap) wrap.style.display = "none";
                }
            });
        }

        if (searchInput) {
            searchInput.addEventListener("input", function () {
                clearTimeout(timer);
                timer = setTimeout(loadProducts, 220);
            });
        }

        if (categorySelect) {
            categorySelect.addEventListener("change", loadProducts);
        }
    }

    // 2. Order Status Update & Cancel + SNS Notification Refresh (my_orders.html)
    function initOrdersPage() {
        const statusButtons = document.querySelectorAll(".update-status-btn");
        const cancelButtons = document.querySelectorAll(".cancel-order-btn");
        const refreshNotifBtn = document.getElementById("refreshNotificationsBtn");
        const notifList = document.getElementById("notificationsList");

        async function refreshNotifications() {
            if (!notifList) return;
            try {
                const res = await fetch("/api/notifications");
                const data = await res.json();
                if (!res.ok || !data.success) return;

                if (!data.notifications.length) {
                    notifList.innerHTML = '<p class="order-meta">No notifications yet.</p>';
                    return;
                }

                notifList.innerHTML = data.notifications
                    .map(function (n) {
                        const modeLabel = n.mode === "aws" ? "Amazon SNS" : "Local SNS Simulation";
                        const statusClass = n.delivery_status === "published_to_sns" ? "status-badge" : "status-badge status-local";
                        return (
                            '<div class="notif-item">' +
                            '<div class="notif-top">' +
                            "<strong>" + escapeHtml(n.subject) + "</strong>" +
                            '<span class="' + statusClass + '">' + escapeHtml(modeLabel) + "</span>" +
                            "</div>" +
                            "<p>" + escapeHtml(n.message) + "</p>" +
                            '<div class="order-meta">' +
                            escapeHtml(n.event_type) + " &bull; " + escapeHtml(n.created_at) +
                            (n.aws_message_id ? " &bull; MessageId: " + escapeHtml(n.aws_message_id) : "") +
                            "</div>" +
                            "</div>"
                        );
                    })
                    .join("");
            } catch (_) {
                // Keep existing list on network hiccup
            }
        }

        statusButtons.forEach(function (btn) {
            btn.addEventListener("click", async function () {
                const orderId = btn.dataset.orderId;
                const select = document.getElementById("statusSelect-" + orderId);
                if (!select) return;
                const newStatus = select.value;

                btn.disabled = true;
                try {
                    const res = await fetch("/api/orders/" + encodeURIComponent(orderId) + "/status", {
                        method: "PATCH",
                        headers: { "Content-Type": "application/json" },
                        body: JSON.stringify({ status: newStatus }),
                    });
                    const data = await res.json();
                    if (!res.ok || !data.success) {
                        throw new Error(data.error || "Could not update order status.");
                    }

                    const badge = document.getElementById("orderBadge-" + orderId);
                    if (badge) {
                        badge.textContent = newStatus;
                        badge.className = "status-badge status-" + newStatus.toLowerCase();
                    }
                    showToast("Order " + orderId + " updated to " + newStatus + " (SNS notification sent).", "success");
                    await refreshNotifications();
                } catch (err) {
                    showToast(err.message || "Status update failed.", "error");
                } finally {
                    btn.disabled = false;
                }
            });
        });

        cancelButtons.forEach(function (btn) {
            btn.addEventListener("click", async function () {
                const orderId = btn.dataset.orderId;
                if (!window.confirm("Cancel and remove order " + orderId + "?")) {
                    return;
                }

                btn.disabled = true;
                try {
                    const res = await fetch("/api/orders/" + encodeURIComponent(orderId), {
                        method: "DELETE",
                    });
                    const data = await res.json();
                    if (!res.ok || !data.success) {
                        throw new Error(data.error || "Could not cancel order.");
                    }

                    const card = document.getElementById("orderCard-" + orderId);
                    if (card) card.remove();
                    showToast("Order " + orderId + " cancelled (SNS notification logged).", "info");
                    await refreshNotifications();
                } catch (err) {
                    showToast(err.message || "Cancellation failed.", "error");
                    btn.disabled = false;
                }
            });
        });

        if (refreshNotifBtn) {
            refreshNotifBtn.addEventListener("click", function () {
                refreshNotifications();
                showToast("Notifications refreshed.", "info");
            });
        }
    }

    document.addEventListener("DOMContentLoaded", function () {
        initProductFilters();
        initOrdersPage();
    });
})();
