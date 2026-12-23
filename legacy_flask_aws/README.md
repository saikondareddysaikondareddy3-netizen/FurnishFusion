# FurnishFusion — Cloud-Ready Furniture E-Commerce Platform (Flask + AWS)

## 1. Project Overview
**FurnishFusion** is a full-stack furniture e-commerce web application built with **Python Flask**, **Boto3**, **HTML5/CSS3/JavaScript**, and **4 core AWS services**:
- **Amazon DynamoDB** (NoSQL persistence)
- **Amazon SNS** (order & account event notifications)
- **AWS IAM Roles & EC2 Instance Profiles** (least-privilege keyless authentication)
- **Amazon EC2** (production cloud hosting with Gunicorn & systemd)

It runs seamlessly in **two cleanly separated modes**:
- **AWS Mode (`APP_MODE=aws` or `auto` on EC2):** Persists data in Amazon DynamoDB and publishes real alerts to Amazon SNS via Boto3's default credential provider chain (IAM Role — **never hardcoded keys**).
- **Local Demo Mode (`APP_MODE=local` or automatic fallback):** Persists all users, products, delivery addresses, orders, and simulated SNS notifications inside `instance/demo_data.json` so everything works and survives restarts without AWS credentials.

Optional real **Firebase Phone Authentication (SMS OTP)** is also wired up for passwordless mobile login (`firebase-admin` server token verification; never uses fake OTPs).

---

## 2. Problem Statement
Traditional small furniture storefronts rely on static catalogs, lack persistent order tracking, expose credentials in code, and fail to notify customers when order statuses change. FurnishFusion solves this with:
- A dynamic multi-image furniture catalog with search and category filtering.
- Secure customer registration, email/password login, and optional real Firebase Phone OTP login.
- Saved delivery addresses and tamper-proof server-side cart/order totals.
- Unique human-readable Order IDs (`FF-YYYYMMDD-XXXXXX`), confirmation pages, and order history.
- Event-driven notifications via **Amazon SNS** (simulated locally when offline).
- Keyless, least-privilege cloud deployment on **Amazon EC2** with **IAM Instance Profiles** and **Amazon DynamoDB**.

---

## 3. Key Features
- **Multi-Image Product Gallery:** 4 curated furniture images per item with thumbnail strip, Prev/Next buttons, and keyboard arrow support.
- **Live Search & Category Filtering:** Powered by `GET /api/products?q=...&category=...`.
- **Full CRUD REST API:** Products, cart items, delivery address, orders, order status updates, and SNS notification logs.
- **Customer Authentication:** Hashed email/password accounts (`werkzeug.security`), protected checkout/address/order routes, and real Firebase Phone OTP integration.
- **Cart & Checkout:** Session-backed compact cart (server-recalculated prices to prevent tampering), Cash on Delivery & UPI on Delivery options.
- **Delivery Address Management:** Validated HTML5 + server-side forms persisted per user.
- **Order Confirmation & Unique Order ID:** Post/Redirect/Get flow (`FF-YYYYMMDD-XXXXXX`) with Copy button and owner-only visibility.
- **My Orders & SNS Alerts Panel:** View history, update order status (`Confirmed` → `Packed` → `Shipped` → `Delivered` → `Cancelled`), cancel orders, and inspect SNS notification logs.

---

## 4. Technology Stack
| Layer | Technology |
|---|---|
| Backend | Python, Flask 3+, Gunicorn |
| AWS SDK | Boto3 (default credential chain) |
| Database | Amazon DynamoDB (AWS Mode) / `instance/demo_data.json` (Local Demo Mode) |
| Notifications | Amazon SNS (AWS Mode) / Local Simulated SNS Log (Local Demo Mode) |
| Access Management | AWS IAM Roles & EC2 Instance Profiles |
| Cloud Hosting | Amazon EC2 (Amazon Linux / Ubuntu) |
| Frontend | HTML5, CSS3, Vanilla JavaScript |
| Optional OTP Auth | Firebase Phone Authentication (`firebase-admin`) |

---

## 5. Project Folder Structure
```text
Furnishfusion/
├── app.py                        # Single-module Flask backend (DynamoDB, SNS, APIs, Auth)
├── requirements.txt              # Python dependencies (Flask, Boto3, Gunicorn, etc.)
├── README.md                     # Documentation & AWS deployment guide
├── .env.example                  # Non-secret environment configuration template
├── .gitignore                    # Ignores venv, .env, DB files, service account keys
│
├── deploy/
│   ├── iam-policy.json           # Least-privilege IAM policy for EC2 Instance Profile
│   └── furnishfusion.service     # systemd unit file for Gunicorn on EC2
│
├── instance/
│   └── demo_data.json            # Persistent Local Demo Mode storage
│
├── static/
│   ├── css/
│   │   └── style.css             # Shared responsive theme & component styles
│   ├── js/
│   │   ├── script.js             # API search, filters, order CRUD & SNS refresh
│   │   ├── gallery.js            # Product multi-image gallery switcher
│   │   └── firebase_auth.js      # Real Firebase Phone OTP client flow
│   └── images/                   # Placeholder folder for custom local product images
│
└── templates/
    ├── index.html                # Storefront with live search & category filter
    ├── product_details.html      # Multi-image gallery & specs
    ├── login.html                # Email login + Firebase OTP link
    ├── register.html             # Account registration
    ├── mobile_login.html         # Real 2-step Firebase Phone OTP UI
    ├── cart.html                 # Shopping cart with thumbnails & qty controls
    ├── address.html              # Saved delivery address form
    ├── checkout.html             # Checkout summary + address + payment method
    ├── order_confirmation.html   # Confirmation with unique Order ID
    ├── my_orders.html            # Order history, status CRUD & SNS notifications
    ├── order_success.html        # Preserved legacy template
    ├── email_login.html          # Preserved placeholder
    └── verify_otp.html           # Preserved placeholder
```

---

## 6. Application Architecture
```mermaid
flowchart LR
    Browser["Customer Browser (HTML/CSS/JS)"] --> EC2["Amazon EC2: Gunicorn + Flask (app.py)"]
    EC2 --> IAM["IAM Role / Instance Profile (Boto3 Default Chain)"]
    IAM --> DDB["Amazon DynamoDB (5 Tables)"]
    IAM --> SNS["Amazon SNS (FurnishFusionOrderAlerts)"]
    EC2 -. "Local Demo Fallback" .-> JSON["instance/demo_data.json"]
    Browser -. "Real SMS OTP" .-> FB["Firebase Phone Auth"]
    FB -. "Signed ID Token" .-> EC2
```

---

## 7. DynamoDB Table Design
| Table Name | Partition Key | Sort Key | Key Attributes |
|---|---|---|---|
| `FurnishFusionUsers` | `user_id` (S) | — | `auth_type`, `name`, `email`, `phone`, `firebase_uid`, `password_hash`, `created_at` |
| `FurnishFusionProducts` | `product_id` (S) | — | `name`, `price`, `category`, `material`, `dimensions`, `stock`, `description`, `image`, `images` |
| `FurnishFusionAddresses` | `user_id` (S) | — | `full_name`, `phone`, `street`, `landmark`, `city`, `state`, `pincode`, `updated_at` |
| `FurnishFusionOrders` | `order_id` (S) | — | `user_id`, `customer_name`, `customer_phone`, `street`, `city`, `state`, `pincode`, `payment_method`, `total_amount`, `status`, `order_items`, `created_at` |
| `FurnishFusionNotifications` | `user_id` (S) | `notification_id` (S) | `event_type`, `subject`, `message`, `aws_message_id`, `delivery_status`, `mode`, `created_at` |

### AWS CLI Commands to Create the 5 DynamoDB Tables
```bash
REGION=ap-south-1

aws dynamodb create-table --region $REGION \
  --table-name FurnishFusionUsers \
  --attribute-definitions AttributeName=user_id,AttributeType=S \
  --key-schema AttributeName=user_id,KeyType=HASH \
  --billing-mode PAY_PER_REQUEST

aws dynamodb create-table --region $REGION \
  --table-name FurnishFusionProducts \
  --attribute-definitions AttributeName=product_id,AttributeType=S \
  --key-schema AttributeName=product_id,KeyType=HASH \
  --billing-mode PAY_PER_REQUEST

aws dynamodb create-table --region $REGION \
  --table-name FurnishFusionAddresses \
  --attribute-definitions AttributeName=user_id,AttributeType=S \
  --key-schema AttributeName=user_id,KeyType=HASH \
  --billing-mode PAY_PER_REQUEST

aws dynamodb create-table --region $REGION \
  --table-name FurnishFusionOrders \
  --attribute-definitions AttributeName=order_id,AttributeType=S \
  --key-schema AttributeName=order_id,KeyType=HASH \
  --billing-mode PAY_PER_REQUEST

aws dynamodb create-table --region $REGION \
  --table-name FurnishFusionNotifications \
  --attribute-definitions AttributeName=user_id,AttributeType=S AttributeName=notification_id,AttributeType=S \
  --key-schema AttributeName=user_id,KeyType=HASH AttributeName=notification_id,KeyType=RANGE \
  --billing-mode PAY_PER_REQUEST
```

---

## 8. IAM Role & Permission Requirements
- **Never hardcode** `AWS_ACCESS_KEY_ID` or `AWS_SECRET_ACCESS_KEY`.
- Create an IAM Role named `FurnishFusionEC2Role` with trusted entity **AWS Service → EC2**.
- Attach the least-privilege policy in [deploy/iam-policy.json](deploy/iam-policy.json) (replace `<ACCOUNT_ID>` with your 12-digit AWS Account ID and adjust region if needed).
- Attach `FurnishFusionEC2Role` as the **Instance Profile** on your EC2 instance. Boto3 authenticates automatically using the EC2 Instance Metadata Service (IMDSv2).

---

## 9. Amazon SNS Topic Configuration
1. Open **Amazon SNS → Topics → Create topic** (Type: **Standard**, Name: `FurnishFusionOrderAlerts`).
2. Copy the **Topic ARN** (e.g. `arn:aws:sns:ap-south-1:<ACCOUNT_ID>:FurnishFusionOrderAlerts`) into `SNS_TOPIC_ARN` in `.env`.
3. Create **Subscriptions** (Email or SMS) and confirm them to receive live alerts for:
   - `CUSTOMER_REGISTERED`
   - `ORDER_PLACED`
   - `ORDER_STATUS_UPDATED`
   - `ORDER_REMOVED`

---

## 10. Local Installation Instructions
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
```

---

## 11. How to Run Locally
```powershell
.\.venv\Scripts\python.exe app.py
```
Open `http://127.0.0.1:5000` in your browser. Without AWS credentials, the app runs automatically in **Local Demo Mode** using `instance/demo_data.json`.

---

## 12. AWS EC2 Deployment Steps
1. Launch an **Amazon Linux 2023** or **Ubuntu 22.04+** EC2 instance (e.g. `t3.micro`).
2. Security Group inbound rules: allow **SSH (22)** from your IP and **HTTP (80)** / **Custom TCP (5000)**.
3. Attach the **IAM Instance Profile** (`FurnishFusionEC2Role`).
4. Connect via SSH and install dependencies:
   ```bash
   sudo dnf update -y && sudo dnf install -y python3 python3-pip git
   sudo mkdir -p /opt/furnishfusion && sudo chown $USER:$USER /opt/furnishfusion
   git clone <your-repo-url> /opt/furnishfusion
   cd /opt/furnishfusion
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   cp .env.example .env
   nano .env   # Set APP_MODE=aws, AWS_REGION, SNS_TOPIC_ARN, FLASK_SECRET_KEY
   ```
5. Configure systemd using [deploy/furnishfusion.service](deploy/furnishfusion.service):
   ```bash
   sudo cp deploy/furnishfusion.service /etc/systemd/system/furnishfusion.service
   sudo systemctl daemon-reload
   sudo systemctl enable --now furnishfusion
   sudo systemctl status furnishfusion
   ```
6. Seed your initial 5 furniture products into `FurnishFusionProducts` (via `POST /api/products` or a one-time script using `DEFAULT_PRODUCTS` in `app.py`).

---

## 13. Environment Variable Configuration
| Variable | Default | Description |
|---|---|---|
| `FLASK_SECRET_KEY` | dev fallback | Session signing key (set a strong random string in production) |
| `FLASK_HOST` | `127.0.0.1` | Bind host (`0.0.0.0` behind EC2/Gunicorn) |
| `FLASK_PORT` | `5000` | Server port |
| `FLASK_DEBUG` | `true` | Set `false` in production |
| `APP_MODE` | `auto` | `auto`, `aws`, or `local` |
| `AWS_REGION` | `ap-south-1` | AWS region for DynamoDB & SNS |
| `DYNAMODB_USERS_TABLE` | `FurnishFusionUsers` | DynamoDB users table |
| `DYNAMODB_PRODUCTS_TABLE` | `FurnishFusionProducts` | DynamoDB products table |
| `DYNAMODB_ADDRESSES_TABLE` | `FurnishFusionAddresses` | DynamoDB addresses table |
| `DYNAMODB_ORDERS_TABLE` | `FurnishFusionOrders` | DynamoDB orders table |
| `DYNAMODB_NOTIFICATIONS_TABLE` | `FurnishFusionNotifications` | DynamoDB SNS log table |
| `SNS_TOPIC_ARN` | *(empty)* | Amazon SNS Topic ARN for order alerts |
| `FIREBASE_*` | *(empty)* | Optional Firebase Web App config for real SMS OTP |
| `FIREBASE_SERVICE_ACCOUNT_PATH` | `serviceAccountKey.json` | Path to Firebase Admin SDK private key |

---

## 14. REST API Endpoints & Testing
| Method | Endpoint | Auth | Description |
|---|---|---|---|
| `GET` | `/api/health`, `/api/status` | No | Active mode (`aws` / `local_demo`), table names, SNS status |
| `GET` | `/api/products?q=&category=` | No | List/search furniture products |
| `GET` | `/api/products/<id>` | No | Get single product |
| `POST` | `/api/products` | Yes | Create product (CRUD) |
| `PUT/PATCH` | `/api/products/<id>` | Yes | Update product (CRUD) |
| `DELETE` | `/api/products/<id>` | Yes | Delete product (CRUD) |
| `GET/POST` | `/api/cart` | No | Get cart / add item |
| `PATCH/DELETE` | `/api/cart/<product_id>` | No | Update quantity / remove item |
| `GET/PUT/POST` | `/api/address` | Yes | Read/save delivery address |
| `GET/POST` | `/api/orders` | Yes | List orders / place order + SNS alert |
| `GET` | `/api/orders/<order_id>` | Yes | Get single order (owner-only) |
| `PATCH` | `/api/orders/<order_id>/status` | Yes | Update status + SNS alert |
| `DELETE` | `/api/orders/<order_id>` | Yes | Cancel & remove order + SNS alert |
| `GET` | `/api/notifications` | Yes | List SNS notification logs |

To verify locally:
```powershell
.\.venv\Scripts\python.exe -m py_compile app.py
```
Then visit `http://127.0.0.1:5000/api/status` to confirm the active storage mode and AWS configuration summary.

---

## 15. Upgraded Features Guide (50 Products, S3, 2-Step Auth, Buy Now)

### 50 Unique Furniture Products & AWS S3 Sync
- `DEFAULT_PRODUCTS` in `app.py` now includes **50 distinct furniture products** across 8 categories with **50 strictly unique primary image URLs**.
- Existing records in `instance/demo_data.json` (users, orders, notifications) are **preserved automatically** when new products merge in.
- To seed all 50 products into Amazon DynamoDB and upload their 50 unique images to Amazon S3:
  ```bash
  # 1. Create a private S3 bucket (recommended):
  aws s3 mb s3://<YOUR_S3_BUCKET_NAME> --region ap-south-1

  # 2. Set S3_BUCKET_NAME=<YOUR_S3_BUCKET_NAME> and APP_MODE=aws in .env
  # 3. Attach deploy/iam-policy.json (includes DynamoDB + SNS + S3) to your EC2 IAM Role
  # 4. Seed all 50 products to DynamoDB:
  python app.py --seed-aws

  # 5. Upload all 50 unique images to S3 and link s3_key in DynamoDB:
  python app.py --upload-s3-images
  ```
- When `S3_USE_PRESIGNED_URLS=true` (default), `app.py` automatically serves signed HTTPS URLs for private S3 objects. You can also upload custom product photos via `POST /api/products/<product_id>/image` (JPG/PNG/WEBP, max 5 MB).

### 2-Step Authentication Flow (Real Mobile OTP → Email & Password)
1. **Step 1 (`/mobile_login`):** Customer verifies their real mobile number via Firebase Phone Auth SMS OTP. Flask verifies the Firebase ID token server-side (`firebase-admin`) and sets `session["otp_verified"] = True`.
2. **Step 2 (`/email-login` or `/login`):** Requires OTP verification first. Shows the verified phone badge and completes login with Email & Password (or lets new users register via `/register`, automatically linking the verified phone).
   - *Requirement:* Place your downloaded Firebase Admin private key at `serviceAccountKey.json` in the project root (never commit it to Git).

### Add to Cart & Buy Now
- **Add to Cart (`POST /add_to_cart`):** Accumulates multiple items inside `session["cart"]`.
- **Buy Now (`POST /buy_now`):** Stores the selected item separately in `session["buy_now_item"]` and jumps straight to `/checkout?mode=buy_now` — **leaving your regular shopping cart completely untouched**.

### Nginx Reverse Proxy on EC2
```bash
sudo dnf install -y nginx   # or apt install -y nginx on Ubuntu
sudo cp deploy/nginx-furnishfusion.conf /etc/nginx/conf.d/furnishfusion.conf
sudo nginx -t && sudo systemctl enable --now nginx
```
