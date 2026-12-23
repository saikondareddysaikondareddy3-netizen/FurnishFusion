// FurnishFusion Browser-Only Prototype (100% localStorage — zero backend/AWS needed!)

(function () {
    const KEYS = {
        users: "ff_proto_users",
        currentUser: "ff_proto_current_user",
        cart: "ff_proto_cart",
        buyNow: "ff_proto_buy_now",
        addresses: "ff_proto_addresses",
        orders: "ff_proto_orders",
        notifs: "ff_proto_notifications",
    };

    const DEMO_EMAIL = "demo@furnishfusion.com";
    const DEMO_PASS = "demo123";
    const STATUSES = ["Confirmed", "Packed", "Shipped", "Delivered", "Cancelled"];

    let visibleLimit = 12;
    let checkoutMode = "cart";
    let pendingViewAfterLogin = null;
    let authMode = "login";

    const products = window.FF_PRODUCTS || [];
    const productMap = Object.fromEntries(products.map(p => [p.product_id, p]));

    // ---------- localStorage Helpers ----------
    function load(key, fallback) {
        try {
            const raw = localStorage.getItem(key);
            return raw ? JSON.parse(raw) : fallback;
        } catch (_) {
            return fallback;
        }
    }

    function save(key, value) {
        localStorage.setItem(key, JSON.stringify(value));
    }

    function seedDemoData(force) {
        const users = load(KEYS.users, null);
        if (force || !users || !users.length) {
            save(KEYS.users, [
                {
                    id: "USR-DEMO01",
                    name: "Demo Shopper",
                    email: DEMO_EMAIL,
                    password: DEMO_PASS,
                    phone: "9876543210",
                },
            ]);
            save(KEYS.addresses, {
                "USR-DEMO01": {
                    full_name: "Demo Shopper",
                    phone: "9876543210",
                    street: "24 MG Road, Indiranagar",
                    landmark: "Near Metro Station",
                    city: "Bengaluru",
                    state: "Karnataka",
                    pincode: "560038",
                },
            });
            const sample = productMap["sofa"] || products[0];
            const sampleOrder = {
                order_id: "FF-DEMO-100001",
                user_id: "USR-DEMO01",
                customer_name: "Demo Shopper",
                customer_phone: "9876543210",
                street: "24 MG Road, Indiranagar",
                landmark: "Near Metro Station",
                city: "Bengaluru",
                state: "Karnataka",
                pincode: "560038",
                payment_method: "Cash on Delivery",
                total_amount: sample ? sample.price : 15000,
                status: "Shipped",
                created_at: new Date().toLocaleString("en-IN"),
                items: sample
                    ? [{ product_id: sample.product_id, name: sample.name, price: sample.price, qty: 1, image: sample.images[0] }]
                    : [],
            };
            save(KEYS.orders, [sampleOrder]);
            save(KEYS.notifs, [
                {
                    user_id: "USR-DEMO01",
                    subject: "Sample Order Shipped: FF-DEMO-100001",
                    message: "Your demo Modern Sofa order is on its way to Bengaluru!",
                    event: "ORDER_STATUS_UPDATED",
                    time: sampleOrder.created_at,
                },
            ]);
            if (force) {
                save(KEYS.cart, []);
                localStorage.removeItem(KEYS.buyNow);
                localStorage.removeItem(KEYS.currentUser);
            }
        }
    }

    function escapeHtml(str) {
        return String(str || "")
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;")
            .replace(/'/g, "&#39;");
    }

    function inr(num) {
        return "₹" + Number(num || 0).toLocaleString("en-IN");
    }

    function toast(msg, type) {
        const holder = document.getElementById("toastHolder");
        const el = document.createElement("div");
        el.className = "toast toast-" + (type || "info");
        el.textContent = msg;
        holder.appendChild(el);
        setTimeout(() => el.remove(), 3000);
    }

    function getCurrentUser() {
        return load(KEYS.currentUser, null);
    }

    function getCart() {
        return load(KEYS.cart, []);
    }

    function getCartCount() {
        return getCart().reduce((sum, i) => sum + (i.qty || 1), 0);
    }

    function updateHeader() {
        const user = getCurrentUser();
        document.getElementById("navCartCount").textContent = getCartCount();
        document.getElementById("navAuthBtn").classList.toggle("hidden", !!user);
        document.getElementById("navLogoutBtn").classList.toggle("hidden", !user);
        document.getElementById("userBanner").innerHTML = user
            ? "Signed in as <strong>" + escapeHtml(user.name) + "</strong> &middot; " + escapeHtml(user.email)
            : 'Preview store &middot; Demo account: <strong>demo@furnishfusion.com</strong> / <strong>demo123</strong>';
    }

    function addNotification(userId, event, subject, message) {
        const all = load(KEYS.notifs, []);
        all.unshift({
            user_id: userId,
            event: event,
            subject: subject,
            message: message,
            time: new Date().toLocaleString("en-IN"),
        });
        save(KEYS.notifs, all.slice(0, 60));
    }

    function makeOrderId() {
        const d = new Date();
        const ymd = d.getFullYear() + String(d.getMonth() + 1).padStart(2, "0") + String(d.getDate()).padStart(2, "0");
        const chars = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789";
        let rnd = "";
        for (let i = 0; i < 6; i++) rnd += chars[Math.floor(Math.random() * chars.length)];
        return "FF-" + ymd + "-" + rnd;
    }

    // ---------- View Router ----------
    const VIEWS = ["home", "login", "cart", "address", "checkout", "confirm", "orders"];
    const PROTECTED = new Set(["address", "checkout", "orders"]);

    function showView(viewName, opts) {
        if (PROTECTED.has(viewName) && !getCurrentUser()) {
            pendingViewAfterLogin = { view: viewName, opts: opts || {} };
            toast("Please login first (try the 1-Click Demo Login!).", "info");
            viewName = "login";
        }

        VIEWS.forEach(v => {
            document.getElementById("view-" + v).classList.toggle("hidden", v !== viewName);
        });
        document.querySelectorAll(".nav-btn[data-view]").forEach(btn => {
            btn.classList.toggle("active", btn.dataset.view === viewName);
        });

        if (viewName === "home") renderProducts();
        if (viewName === "cart") renderCart();
        if (viewName === "address") fillAddressForm("addr");
        if (viewName === "checkout") renderCheckout();
        if (viewName === "orders") renderOrders();
        if (viewName === "confirm" && opts && opts.order) renderConfirm(opts.order);
        updateHeader();
        window.scrollTo({ top: 0, behavior: "smooth" });
    }

    // ---------- Products & Gallery ----------
    function populateCategories() {
        const select = document.getElementById("categorySelect");
        const cats = [...new Set(products.map(p => p.category))].sort();
        select.innerHTML = '<option value="All">All Categories (' + products.length + ")</option>" +
            cats.map(c => '<option value="' + escapeHtml(c) + '">' + escapeHtml(c) + "</option>").join("");
    }

    function getFilteredProducts() {
        const q = document.getElementById("searchInput").value.trim().toLowerCase();
        const cat = document.getElementById("categorySelect").value;
        return products.filter(p => {
            if (cat && cat !== "All" && p.category !== cat) return false;
            if (!q) return true;
            return (p.name + " " + p.category + " " + p.material + " " + p.description).toLowerCase().includes(q);
        });
    }

    function renderProducts() {
        const list = getFilteredProducts();
        const shown = list.slice(0, visibleLimit);
        document.getElementById("filterCount").textContent =
            "Showing " + shown.length + " of " + list.length + " furniture items";

        const grid = document.getElementById("productGrid");
        if (!shown.length) {
            grid.innerHTML = '<div class="card" style="grid-column:1/-1; text-align:center;"><h3>No matching furniture found</h3></div>';
        } else {
            grid.innerHTML = shown.map(p =>
                '<div class="product-card">' +
                    '<div class="img-wrap" data-open="' + escapeHtml(p.product_id) + '">' +
                        '<img src="' + escapeHtml(p.images[0]) + '" alt="' + escapeHtml(p.name) + '" loading="lazy">' +
                        '<span class="photo-count">' + p.images.length + ' photos</span>' +
                    "</div>" +
                    '<div class="product-meta"><span>' + escapeHtml(p.category) + "</span></div>" +
                    '<h3 data-open="' + escapeHtml(p.product_id) + '">' + escapeHtml(p.name) + "</h3>" +
                    '<p class="price">' + inr(p.price) + "</p>" +
                    '<p class="desc">' + escapeHtml(p.description) + "</p>" +
                    '<div class="card-actions">' +
                        '<button class="btn btn-secondary" data-add="' + escapeHtml(p.product_id) + '">Add to cart</button>' +
                        '<button class="btn" data-buy="' + escapeHtml(p.product_id) + '">Buy now</button>' +
                        '<button class="btn-details-link" data-open="' + escapeHtml(p.product_id) + '">View details</button>' +
                    "</div>" +
                "</div>"
            ).join("");
        }

        const rem = list.length - shown.length;
        const wrap = document.getElementById("loadMoreWrap");
        wrap.classList.toggle("hidden", rem <= 0);
        if (rem > 0) {
            document.getElementById("loadMoreBtn").textContent = "Load More (" + rem + " remaining)";
        }
    }

    function openProductModal(pid) {
        const p = productMap[pid];
        if (!p) return;
        const thumbs = p.images.map((u, i) =>
            '<img src="' + escapeHtml(u) + '" data-src="' + escapeHtml(u) + '" class="' + (i === 0 ? "active" : "") + '" alt="View ' + (i + 1) + '">'
        ).join("");
        document.getElementById("modalContent").innerHTML =
            '<div class="two-col">' +
                "<div>" +
                    '<img id="modalMainImg" class="gallery-main" src="' + escapeHtml(p.images[0]) + '" alt="' + escapeHtml(p.name) + '">' +
                    '<div class="gallery-thumbs" id="modalThumbs">' + thumbs + "</div>" +
                "</div>" +
                "<div>" +
                    '<span class="pill">' + escapeHtml(p.category) + "</span>" +
                    '<h2 style="color:var(--brown); margin:8px 0;">' + escapeHtml(p.name) + "</h2>" +
                    '<p class="price" style="font-size:24px;">' + inr(p.price) + "</p>" +
                    '<p style="margin:10px 0;">' + escapeHtml(p.description) + "</p>" +
                    '<div style="background:var(--cream); padding:12px; border-radius:8px; font-size:13px; margin:12px 0;">' +
                        "<p><strong>Material:</strong> " + escapeHtml(p.material) + "</p>" +
                        "<p><strong>Dimensions:</strong> " + escapeHtml(p.dimensions) + "</p>" +
                        "<p><strong>Delivery:</strong> Free home delivery</p>" +
                    "</div>" +
                    '<div style="display:flex; gap:8px; align-items:center; flex-wrap:wrap; margin-top:14px;">' +
                        '<label for="modalQty"><strong>Qty:</strong></label>' +
                        '<input id="modalQty" type="number" min="1" max="10" value="1" style="width:68px; padding:8px; border:1px solid #ccc; border-radius:6px;">' +
                        '<button class="btn" id="modalAddBtn">Add to Cart</button>' +
                        '<button class="btn btn-green" id="modalBuyBtn">Buy Now</button>' +
                    "</div>" +
                "</div>" +
            "</div>";

        document.querySelectorAll("#modalThumbs img").forEach(img => {
            img.addEventListener("click", () => {
                document.getElementById("modalMainImg").src = img.dataset.src;
                document.querySelectorAll("#modalThumbs img").forEach(t => t.classList.remove("active"));
                img.classList.add("active");
            });
        });
        document.getElementById("modalAddBtn").onclick = () => {
            const q = Math.max(1, Math.min(10, parseInt(document.getElementById("modalQty").value, 10) || 1));
            addToCart(pid, q);
        };
        document.getElementById("modalBuyBtn").onclick = () => {
            const q = Math.max(1, Math.min(10, parseInt(document.getElementById("modalQty").value, 10) || 1));
            document.getElementById("productModal").classList.add("hidden");
            startBuyNow(pid, q);
        };
        document.getElementById("productModal").classList.remove("hidden");
    }

    // ---------- Cart & Buy Now ----------
    function addToCart(pid, qty) {
        const p = productMap[pid];
        if (!p) return;
        const cart = getCart();
        const existing = cart.find(i => i.product_id === pid);
        if (existing) {
            existing.qty = Math.min(20, existing.qty + qty);
        } else {
            cart.push({ product_id: pid, name: p.name, price: p.price, image: p.images[0], qty: qty });
        }
        save(KEYS.cart, cart);
        updateHeader();
        toast("Added " + p.name + " to cart!", "success");
    }

    function startBuyNow(pid, qty) {
        const p = productMap[pid];
        if (!p) return;
        save(KEYS.buyNow, { product_id: pid, name: p.name, price: p.price, image: p.images[0], qty: qty });
        checkoutMode = "buy_now";
        showView("checkout");
    }

    function renderCart() {
        const cart = getCart();
        const container = document.getElementById("cartContent");
        if (!cart.length) {
            container.innerHTML =
                '<p class="muted" style="padding:20px 0;">Your cart is empty.</p>' +
                '<button class="btn" id="emptyShopBtn">Continue Shopping</button>';
            document.getElementById("emptyShopBtn").onclick = () => showView("home");
            return;
        }
        const total = cart.reduce((s, i) => s + i.price * i.qty, 0);
        container.innerHTML = cart.map(i =>
            '<div class="list-row">' +
                '<div class="row-left">' +
                    '<img class="thumb" src="' + escapeHtml(i.image) + '" alt="' + escapeHtml(i.name) + '">' +
                    "<div><strong>" + escapeHtml(i.name) + "</strong><div class='muted'>" + inr(i.price) + "</div></div>" +
                "</div>" +
                '<div class="qty-box">' +
                    '<button class="btn btn-sm" data-dec="' + escapeHtml(i.product_id) + '">−</button>' +
                    "<span><strong>" + i.qty + "</strong></span>" +
                    '<button class="btn btn-sm" data-inc="' + escapeHtml(i.product_id) + '">+</button>' +
                    '<strong style="min-width:85px; text-align:right; color:var(--green);">' + inr(i.price * i.qty) + "</strong>" +
                    '<button class="btn btn-danger btn-sm" data-rem="' + escapeHtml(i.product_id) + '">Remove</button>' +
                "</div>" +
            "</div>"
        ).join("") +
        '<div style="text-align:right; font-size:20px; font-weight:bold; color:var(--green); margin-top:16px;">Total: ' + inr(total) + "</div>" +
        '<div style="display:flex; justify-content:space-between; margin-top:18px; flex-wrap:wrap; gap:10px;">' +
            '<button class="btn btn-secondary" id="cartContinueBtn">Continue Shopping</button>' +
            '<button class="btn btn-green" id="cartCheckoutBtn">Proceed to Checkout</button>' +
        "</div>";

        document.getElementById("cartContinueBtn").onclick = () => showView("home");
        document.getElementById("cartCheckoutBtn").onclick = () => {
            checkoutMode = "cart";
            showView("checkout");
        };
        container.querySelectorAll("[data-inc]").forEach(b => b.onclick = () => changeQty(b.dataset.inc, 1));
        container.querySelectorAll("[data-dec]").forEach(b => b.onclick = () => changeQty(b.dataset.dec, -1));
        container.querySelectorAll("[data-rem]").forEach(b => b.onclick = () => {
            save(KEYS.cart, getCart().filter(i => i.product_id !== b.dataset.rem));
            renderCart();
            updateHeader();
        });
    }

    function changeQty(pid, delta) {
        let cart = getCart();
        const item = cart.find(i => i.product_id === pid);
        if (!item) return;
        item.qty += delta;
        if (item.qty <= 0) cart = cart.filter(i => i.product_id !== pid);
        else item.qty = Math.min(20, item.qty);
        save(KEYS.cart, cart);
        renderCart();
        updateHeader();
    }

    // ---------- Address & Checkout ----------
    function fillAddressForm(prefix) {
        const user = getCurrentUser();
        if (!user) return;
        const saved = load(KEYS.addresses, {})[user.id] || {};
        document.getElementById(prefix + "Name").value = saved.full_name || user.name || "";
        document.getElementById(prefix + "Phone").value = saved.phone || user.phone || "";
        document.getElementById(prefix + "Street").value = saved.street || "";
        document.getElementById(prefix + "Landmark").value = saved.landmark || "";
        document.getElementById(prefix + "City").value = saved.city || "";
        document.getElementById(prefix + "State").value = saved.state || "";
        document.getElementById(prefix + "Pin").value = saved.pincode || "";
    }

    function renderCheckout() {
        const buyNowItem = load(KEYS.buyNow, null);
        const items = checkoutMode === "buy_now" && buyNowItem ? [buyNowItem] : getCart();
        if (!items.length) {
            toast("Your cart is empty — add furniture first.", "info");
            showView("home");
            return;
        }
        document.getElementById("buyNowBadge").classList.toggle("hidden", checkoutMode !== "buy_now");
        fillAddressForm("co");
        const total = items.reduce((s, i) => s + i.price * i.qty, 0);
        document.getElementById("placeOrderBtn").textContent = "Place Order (" + inr(total) + ")";
        document.getElementById("checkoutSummary").innerHTML = items.map(i =>
            '<div class="list-row">' +
                '<div class="row-left">' +
                    '<img class="thumb" src="' + escapeHtml(i.image) + '" alt="' + escapeHtml(i.name) + '">' +
                    "<div><strong>" + escapeHtml(i.name) + "</strong><div class='muted'>" + inr(i.price) + " × " + i.qty + "</div></div>" +
                "</div>" +
                "<strong>" + inr(i.price * i.qty) + "</strong>" +
            "</div>"
        ).join("") +
        '<div style="display:flex; justify-content:space-between; font-size:19px; font-weight:bold; color:var(--green); margin-top:14px;">' +
            "<span>Total</span><span>" + inr(total) + "</span>" +
        "</div>" +
        '<p class="muted" style="margin-top:10px;">Free home delivery included.</p>';
    }

    function renderConfirm(order) {
        document.getElementById("confirmContent").innerHTML =
            '<div style="text-align:center; padding-bottom:18px; border-bottom:1px solid var(--border); margin-bottom:18px;">' +
                '<div style="font-size:44px; color:#1e6b3a;">&#10003;</div>' +
                '<h1 style="color:#1e6b3a;">Order Placed Successfully!</h1>' +
                '<p class="muted" style="margin-top:4px;">Order ID: <strong>' + escapeHtml(order.order_id) + "</strong></p>" +
                '<p style="margin-top:6px;"><span class="pill pill-green">' + escapeHtml(order.status) + "</span> &bull; " + escapeHtml(order.payment_method) + "</p>" +
            "</div>" +
            '<div class="two-col" style="margin-bottom:16px;">' +
                '<div style="background:var(--cream); padding:14px; border-radius:9px; font-size:14px;">' +
                    "<h3>Delivery Address</h3>" +
                    "<p><strong>" + escapeHtml(order.customer_name) + "</strong></p>" +
                    "<p>" + escapeHtml(order.street) + "</p>" +
                    (order.landmark ? "<p>Landmark: " + escapeHtml(order.landmark) + "</p>" : "") +
                    "<p>" + escapeHtml(order.city) + ", " + escapeHtml(order.state) + " - " + escapeHtml(order.pincode) + "</p>" +
                    "<p>Phone: " + escapeHtml(order.customer_phone) + "</p>" +
                "</div>" +
                '<div style="background:var(--cream); padding:14px; border-radius:9px; font-size:14px;">' +
                    "<h3>Summary</h3>" +
                    order.items.map(i => "<p>" + escapeHtml(i.name) + " × " + i.qty + " — <strong>" + inr(i.price * i.qty) + "</strong></p>").join("") +
                    '<p style="margin-top:10px; font-size:18px; color:var(--green);"><strong>Total: ' + inr(order.total_amount) + "</strong></p>" +
                "</div>" +
            "</div>" +
            '<div style="text-align:center; display:flex; justify-content:center; gap:10px; flex-wrap:wrap;">' +
                '<button class="btn btn-green" id="confOrdersBtn">View My Orders</button>' +
                '<button class="btn" id="confShopBtn">Continue Shopping</button>' +
            "</div>";
        document.getElementById("confOrdersBtn").onclick = () => showView("orders");
        document.getElementById("confShopBtn").onclick = () => showView("home");
    }

    // ---------- Orders & Simulated Notifications ----------
    function statusPillClass(st) {
        if (st === "Cancelled") return "pill pill-red";
        if (st === "Packed" || st === "Shipped") return "pill pill-warn";
        return "pill pill-green";
    }

    function renderOrders() {
        const user = getCurrentUser();
        const orders = load(KEYS.orders, []).filter(o => o.user_id === user.id);
        const listEl = document.getElementById("ordersList");
        if (!orders.length) {
            listEl.innerHTML =
                '<div class="card" style="text-align:center;"><h3>No Orders Yet</h3>' +
                '<p class="muted" style="margin:8px 0 14px;">Place your first order to see it tracked here.</p>' +
                '<button class="btn" id="ordShopBtn">Start Shopping</button></div>';
            document.getElementById("ordShopBtn").onclick = () => showView("home");
        } else {
            listEl.innerHTML = orders.map(o =>
                '<div class="order-card">' +
                    '<div class="order-top">' +
                        "<div><strong>" + escapeHtml(o.order_id) + '</strong><div class="muted">' + escapeHtml(o.created_at) + " &bull; " + escapeHtml(o.payment_method) + "</div></div>" +
                        '<span class="' + statusPillClass(o.status) + '">' + escapeHtml(o.status) + "</span>" +
                    "</div>" +
                    o.items.map(i =>
                        '<div class="list-row" style="padding:8px 0;">' +
                            '<div class="row-left"><img class="thumb" src="' + escapeHtml(i.image) + '" alt=""><div><strong>' + escapeHtml(i.name) + '</strong><div class="muted">' + inr(i.price) + " × " + i.qty + "</div></div></div>" +
                            "<strong>" + inr(i.price * i.qty) + "</strong>" +
                        "</div>"
                    ).join("") +
                    '<div class="order-bottom">' +
                        '<span class="muted">Deliver to: <strong>' + escapeHtml(o.customer_name) + "</strong>, " + escapeHtml(o.city) + " - " + escapeHtml(o.pincode) + "</span>" +
                        '<strong style="color:var(--green); font-size:17px;">Total: ' + inr(o.total_amount) + "</strong>" +
                    "</div>" +
                    '<div style="display:flex; gap:8px; align-items:center; flex-wrap:wrap; margin-top:10px;">' +
                        '<select data-sel="' + escapeHtml(o.order_id) + '" style="padding:6px; border-radius:6px; border:1px solid #ccc;">' +
                            STATUSES.map(st => '<option value="' + st + '"' + (st === o.status ? " selected" : "") + ">" + st + "</option>").join("") +
                        "</select>" +
                        '<button class="btn btn-green btn-sm" data-upd="' + escapeHtml(o.order_id) + '">Update Status</button>' +
                        '<button class="btn btn-danger btn-sm" data-del="' + escapeHtml(o.order_id) + '">Cancel &amp; Remove</button>' +
                    "</div>" +
                "</div>"
            ).join("");

            listEl.querySelectorAll("[data-upd]").forEach(btn => {
                btn.onclick = () => {
                    const oid = btn.dataset.upd;
                    const sel = listEl.querySelector('[data-sel="' + oid + '"]');
                    const all = load(KEYS.orders, []);
                    const ord = all.find(x => x.order_id === oid && x.user_id === user.id);
                    if (!ord) return;
                    ord.status = sel.value;
                    save(KEYS.orders, all);
                    addNotification(user.id, "ORDER_STATUS_UPDATED", "Order " + oid + ": " + ord.status, "Your order status is now '" + ord.status + "'.");
                    toast("Order " + oid + " updated to " + ord.status, "success");
                    renderOrders();
                };
            });

            listEl.querySelectorAll("[data-del]").forEach(btn => {
                btn.onclick = () => {
                    const oid = btn.dataset.del;
                    if (!window.confirm("Remove order " + oid + "?")) return;
                    save(KEYS.orders, load(KEYS.orders, []).filter(x => !(x.order_id === oid && x.user_id === user.id)));
                    addNotification(user.id, "ORDER_REMOVED", "Order " + oid + " Cancelled", "Your order " + oid + " has been removed.");
                    toast("Order removed.", "info");
                    renderOrders();
                };
            });
        }

        const notifs = load(KEYS.notifs, []).filter(n => n.user_id === user.id);
        document.getElementById("notifList").innerHTML = notifs.length
            ? notifs.map(n =>
                '<div class="notif-item">' +
                    "<strong>" + escapeHtml(n.subject) + "</strong><p>" + escapeHtml(n.message) + "</p>" +
                    '<span class="muted">' + escapeHtml(n.event) + " &bull; " + escapeHtml(n.time) + "</span>" +
                "</div>"
            ).join("")
            : '<p class="muted">No notifications yet.</p>';
    }

    // ---------- Event Listeners ----------
    function finishLogin(user) {
        save(KEYS.currentUser, { id: user.id, name: user.name, email: user.email, phone: user.phone || "" });
        toast("Welcome, " + user.name + "!", "success");
        const next = pendingViewAfterLogin;
        pendingViewAfterLogin = null;
        if (next) showView(next.view, next.opts);
        else showView("home");
    }

    document.addEventListener("DOMContentLoaded", () => {
        seedDemoData(false);
        populateCategories();
        updateHeader();

        // Navigation buttons
        document.querySelectorAll("[data-view]").forEach(el => {
            el.addEventListener("click", () => showView(el.dataset.view));
        });
        document.getElementById("shopNowBtn").onclick = () => {
            document.getElementById("productsSection").scrollIntoView({ behavior: "smooth" });
        };
        document.getElementById("navLogoutBtn").onclick = () => {
            localStorage.removeItem(KEYS.currentUser);
            toast("Logged out.", "info");
            showView("home");
        };
        document.getElementById("resetDemoBtn").onclick = () => {
            if (!window.confirm("Reset prototype demo data in your browser?")) return;
            seedDemoData(true);
            toast("Demo data reset!", "info");
            showView("home");
        };

        // Search & Filter
        document.getElementById("searchInput").addEventListener("input", () => {
            visibleLimit = 12;
            renderProducts();
        });
        document.getElementById("categorySelect").addEventListener("change", () => {
            visibleLimit = 12;
            renderProducts();
        });
        document.getElementById("loadMoreBtn").onclick = () => {
            visibleLimit += 12;
            renderProducts();
        };

        // Product Grid delegated clicks
        document.getElementById("productGrid").addEventListener("click", e => {
            const openEl = e.target.closest("[data-open]");
            const addEl = e.target.closest("[data-add]");
            const buyEl = e.target.closest("[data-buy]");
            if (openEl) openProductModal(openEl.dataset.open);
            else if (addEl) addToCart(addEl.dataset.add, 1);
            else if (buyEl) startBuyNow(buyEl.dataset.buy, 1);
        });

        // Modal close
        document.getElementById("closeModalBtn").onclick = () => {
            document.getElementById("productModal").classList.add("hidden");
        };
        document.getElementById("productModal").addEventListener("click", e => {
            if (e.target.id === "productModal") {
                document.getElementById("productModal").classList.add("hidden");
            }
        });

        // Auth toggle (Login <-> Register)
        document.getElementById("authToggleBtn").onclick = () => {
            authMode = authMode === "login" ? "register" : "login";
            document.getElementById("loginForm").classList.toggle("hidden", authMode !== "login");
            document.getElementById("registerForm").classList.toggle("hidden", authMode !== "register");
            document.getElementById("authTitle").textContent =
                authMode === "login" ? "Sign in to FurnishFusion" : "Create an account";
            document.getElementById("authSubtitle").textContent =
                authMode === "login" ? "Use the sample account below or enter your own email." : "Saved locally in your browser.";
            document.getElementById("authToggleText").textContent =
                authMode === "login" ? "New to FurnishFusion?" : "Already have an account?";
            document.getElementById("authToggleBtn").textContent =
                authMode === "login" ? "Create an account" : "Sign in";
        };

        // 1-Click Demo Login
        document.getElementById("fillDemoBtn").onclick = () => {
            document.getElementById("loginEmail").value = DEMO_EMAIL;
            document.getElementById("loginPassword").value = DEMO_PASS;
            const demoUser = load(KEYS.users, []).find(u => u.email === DEMO_EMAIL);
            if (demoUser) finishLogin(demoUser);
        };

        // Email Login Form
        document.getElementById("loginForm").addEventListener("submit", e => {
            e.preventDefault();
            const email = document.getElementById("loginEmail").value.trim().toLowerCase();
            const pass = document.getElementById("loginPassword").value;
            const user = load(KEYS.users, []).find(u => u.email === email && u.password === pass);
            if (!user) {
                toast("Invalid email or password. Try demo@furnishfusion.com / demo123.", "error");
                return;
            }
            finishLogin(user);
        });

        // Register Form
        document.getElementById("registerForm").addEventListener("submit", e => {
            e.preventDefault();
            const name = document.getElementById("regName").value.trim();
            const email = document.getElementById("regEmail").value.trim().toLowerCase();
            const pass = document.getElementById("regPassword").value;
            const users = load(KEYS.users, []);
            if (users.some(u => u.email === email)) {
                toast("Email already exists. Please login.", "error");
                return;
            }
            const newUser = { id: "USR-" + Date.now().toString(36).toUpperCase(), name, email, password: pass, phone: "" };
            users.push(newUser);
            save(KEYS.users, users);
            addNotification(newUser.id, "CUSTOMER_REGISTERED", "Welcome to FurnishFusion!", "Hello " + name + ", your demo account is ready.");
            finishLogin(newUser);
        });

        // Save Address Form
        document.getElementById("addressForm").addEventListener("submit", e => {
            e.preventDefault();
            const user = getCurrentUser();
            if (!user) return;
            const all = load(KEYS.addresses, {});
            all[user.id] = {
                full_name: document.getElementById("addrName").value.trim(),
                phone: document.getElementById("addrPhone").value.replace(/\D/g, ""),
                street: document.getElementById("addrStreet").value.trim(),
                landmark: document.getElementById("addrLandmark").value.trim(),
                city: document.getElementById("addrCity").value.trim(),
                state: document.getElementById("addrState").value.trim(),
                pincode: document.getElementById("addrPin").value.replace(/\D/g, ""),
            };
            save(KEYS.addresses, all);
            toast("Delivery address saved in browser!", "success");
        });

        // Place Order Form
        document.getElementById("checkoutForm").addEventListener("submit", e => {
            e.preventDefault();
            const user = getCurrentUser();
            if (!user) return;
            const buyNowItem = load(KEYS.buyNow, null);
            const items = checkoutMode === "buy_now" && buyNowItem ? [buyNowItem] : getCart();
            if (!items.length) return;

            const addr = {
                full_name: document.getElementById("coName").value.trim(),
                phone: document.getElementById("coPhone").value.replace(/\D/g, ""),
                street: document.getElementById("coStreet").value.trim(),
                landmark: document.getElementById("coLandmark").value.trim(),
                city: document.getElementById("coCity").value.trim(),
                state: document.getElementById("coState").value.trim(),
                pincode: document.getElementById("coPin").value.replace(/\D/g, ""),
            };
            const allAddr = load(KEYS.addresses, {});
            allAddr[user.id] = addr;
            save(KEYS.addresses, allAddr);

            const payment = document.querySelector('input[name="coPayment"]:checked').value;
            const total = items.reduce((s, i) => s + i.price * i.qty, 0);
            const order = {
                order_id: makeOrderId(),
                user_id: user.id,
                customer_name: addr.full_name,
                customer_phone: addr.phone,
                street: addr.street,
                landmark: addr.landmark,
                city: addr.city,
                state: addr.state,
                pincode: addr.pincode,
                payment_method: payment,
                total_amount: total,
                status: "Confirmed",
                created_at: new Date().toLocaleString("en-IN"),
                items: items,
            };

            const orders = load(KEYS.orders, []);
            orders.unshift(order);
            save(KEYS.orders, orders);
            addNotification(
                user.id,
                "ORDER_PLACED",
                "Order Confirmed: " + order.order_id,
                "Hi " + addr.full_name + ", your order for " + inr(total) + " will ship to " + addr.city + "!"
            );

            if (checkoutMode === "buy_now") {
                localStorage.removeItem(KEYS.buyNow);
            } else {
                save(KEYS.cart, []);
            }
            toast("Order " + order.order_id + " placed!", "success");
            showView("confirm", { order: order });
        });

        renderProducts();
    });
})();
