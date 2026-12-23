"""
app.py - FurnishFusion Full-Stack Furniture E-Commerce Backend (Single-Module)

Stack:
  - Backend: Python + Flask
  - Cloud SDK: Boto3 (default credential provider chain / EC2 IAM Instance Profile)
  - Database: Amazon DynamoDB (AWS Mode) OR persistent instance/demo_data.json (Local Demo Mode)
  - Notifications: Amazon SNS (AWS Mode) OR simulated & logged notifications (Local Demo Mode)
  - Hosting: Ready for Amazon EC2 (with Gunicorn + systemd + IAM Role)
  - Optional Auth: Real Firebase Phone OTP (via firebase-admin, never fake OTP)

Security rules enforced:
  - Zero hardcoded AWS access keys or secret keys anywhere in this project.
  - Only non-secret configuration is read from environment variables.
  - Uses Boto3's default credential provider chain (IAM Role on EC2).
"""

import json
import logging
import os
import re
import secrets
import string
import tempfile
import threading
from datetime import datetime
from decimal import Decimal
from functools import wraps
from urllib.parse import urlparse

from flask import (
    Flask,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash

# Optional AWS SDK (Boto3) import
try:
    import boto3
    from boto3.dynamodb.conditions import Attr, Key
    from botocore.exceptions import BotoCoreError, ClientError, NoCredentialsError

    BOTO3_AVAILABLE = True
except ImportError:
    BOTO3_AVAILABLE = False
    boto3 = None
    Attr = None
    Key = None
    BotoCoreError = Exception
    ClientError = Exception
    NoCredentialsError = Exception


# -------------------------------------------------------
# Environment Configuration (non-secret values only)
# -------------------------------------------------------

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
INSTANCE_DIR = os.path.join(BASE_DIR, "instance")


def load_env_file(path):
    """Load non-secret key=value config from .env if present."""
    try:
        from dotenv import load_dotenv

        load_dotenv(path)
        return
    except ImportError:
        pass

    if not os.path.exists(path):
        return
    with open(path, "r", encoding="utf-8") as env_file:
        for raw_line in env_file:
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            if key and key not in os.environ:
                os.environ[key] = value


load_env_file(os.path.join(BASE_DIR, ".env"))

app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY", "furnishfusion-local-dev-secret-change-me")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("furnishfusion")

# AWS non-secret settings (uses EC2 IAM Instance Profile / default Boto3 chain)
AWS_REGION = os.environ.get("AWS_REGION", "ap-south-1").strip()
APP_MODE_CONFIG = os.environ.get("APP_MODE", "auto").strip().lower()  # auto | aws | local
SNS_TOPIC_ARN = os.environ.get("SNS_TOPIC_ARN", "").strip()
S3_BUCKET_NAME = os.environ.get("S3_BUCKET_NAME", "").strip()
S3_IMAGES_PREFIX = os.environ.get("S3_IMAGES_PREFIX", "products/").strip().lstrip("/")
if S3_IMAGES_PREFIX and not S3_IMAGES_PREFIX.endswith("/"):
    S3_IMAGES_PREFIX += "/"
S3_PUBLIC_BASE_URL = os.environ.get("S3_PUBLIC_BASE_URL", "").strip().rstrip("/")
S3_USE_PRESIGNED_URLS = os.environ.get("S3_USE_PRESIGNED_URLS", "true").strip().lower() in ("1", "true", "yes")
ALLOWED_IMAGE_EXTENSIONS = {"jpg", "jpeg", "png", "webp"}

TABLE_NAMES = {
    "users": os.environ.get("DYNAMODB_USERS_TABLE", "FurnishFusionUsers").strip(),
    "products": os.environ.get("DYNAMODB_PRODUCTS_TABLE", "FurnishFusionProducts").strip(),
    "addresses": os.environ.get("DYNAMODB_ADDRESSES_TABLE", "FurnishFusionAddresses").strip(),
    "orders": os.environ.get("DYNAMODB_ORDERS_TABLE", "FurnishFusionOrders").strip(),
    "notifications": os.environ.get("DYNAMODB_NOTIFICATIONS_TABLE", "FurnishFusionNotifications").strip(),
}

ALLOWED_ORDER_STATUSES = ("Confirmed", "Packed", "Shipped", "Delivered", "Cancelled")
ALLOWED_PAYMENT_METHODS = ("Cash on Delivery", "UPI on Delivery")


def _build_product(pid, name, price, category, material, dimensions, stock, description, primary_id, extra_ids):
    """Build a catalog product dict with a unique primary image and multi-angle gallery."""
    primary_url = f"https://images.unsplash.com/{primary_id}?w=800"
    gallery = [primary_url] + [
        f"https://images.unsplash.com/{eid}?w=800" for eid in extra_ids if eid != primary_id
    ]
    return {
        "product_id": pid,
        "name": name,
        "price": price,
        "category": category,
        "material": material,
        "dimensions": dimensions,
        "stock": stock,
        "description": description,
        "image": primary_url,
        "images": gallery,
        "s3_key": "",
    }


# 50 Unique Furniture Products (each with a unique primary Unsplash image URL)
DEFAULT_PRODUCTS = {
    # --- Original 5 flagship products (IDs & prices preserved) ---
    "sofa": {
        "product_id": "sofa",
        "name": "Modern Sofa",
        "price": 15000,
        "category": "Living Room",
        "material": "Solid Wood Frame & Velvet Fabric",
        "dimensions": "210 cm (W) × 88 cm (D) × 82 cm (H)",
        "stock": 12,
        "description": "Modern and comfortable 3-seater sofa crafted to elevate your living room with plush cushioning and durable fabric.",
        "image": "https://images.unsplash.com/photo-1555041469-a586c61ea9bc?w=600",
        "images": [
            "https://images.unsplash.com/photo-1555041469-a586c61ea9bc?w=800",
            "https://images.unsplash.com/photo-1493663284031-b7e3aefcae8e?w=800",
            "https://images.unsplash.com/photo-1540574163026-643ea20ade25?w=800",
            "https://images.unsplash.com/photo-1567016432779-094069958ea5?w=800",
        ],
        "s3_key": "",
    },
    "chair": {
        "product_id": "chair",
        "name": "Wooden Chair",
        "price": 3000,
        "category": "Seating",
        "material": "Seasoned Sheesham Wood",
        "dimensions": "52 cm (W) × 54 cm (D) × 84 cm (H)",
        "stock": 28,
        "description": "Comfortable and stylish handcrafted wooden chair that fits effortlessly in dining rooms, studies, or cozy corners.",
        "image": "https://images.unsplash.com/photo-1503602642458-232111445657?w=600",
        "images": [
            "https://images.unsplash.com/photo-1503602642458-232111445657?w=800",
            "https://images.unsplash.com/photo-1506439773649-6e0eb8cfb237?w=800",
            "https://images.unsplash.com/photo-1519947486511-46149fa0a254?w=800",
            "https://images.unsplash.com/photo-1592078615290-033ee584e267?w=800",
        ],
        "s3_key": "",
    },
    "table": {
        "product_id": "table",
        "name": "Dining Table",
        "price": 8000,
        "category": "Dining Room",
        "material": "Engineered Oak & Solid Wood Legs",
        "dimensions": "150 cm (W) × 90 cm (D) × 76 cm (H)",
        "stock": 10,
        "description": "Spacious 4-to-6 seater dining table featuring a smooth warm finish designed for everyday family meals and gatherings.",
        "image": "https://images.unsplash.com/photo-1617806118233-18e1de247200?w=600",
        "images": [
            "https://images.unsplash.com/photo-1617806118233-18e1de247200?w=800",
            "https://images.unsplash.com/photo-1530018607912-eff2daa1bac4?w=800",
            "https://images.unsplash.com/photo-1577140917170-285929fb55b7?w=800",
            "https://images.unsplash.com/photo-1533090481720-856c6e3c1fdc?w=800",
        ],
        "s3_key": "",
    },
    "bed": {
        "product_id": "bed",
        "name": "Queen Platform Bed",
        "price": 22000,
        "category": "Bedroom",
        "material": "Kiln-Dried Teak Wood",
        "dimensions": "205 cm (L) × 162 cm (W) × 95 cm (H)",
        "stock": 7,
        "description": "Minimalist queen-size platform bed frame with sturdy wooden slats, warm grain finish, and under-bed ventilation.",
        "image": "https://images.unsplash.com/photo-1505693416388-ac5ce068fe85?w=600",
        "images": [
            "https://images.unsplash.com/photo-1505693416388-ac5ce068fe85?w=800",
            "https://images.unsplash.com/photo-1540518614846-7eded433c457?w=800",
            "https://images.unsplash.com/photo-1522771739844-6a9f6d5f14af?w=800",
            "https://images.unsplash.com/photo-1560185893-a55cbc8c57e8?w=800",
        ],
        "s3_key": "",
    },
    "bookshelf": {
        "product_id": "bookshelf",
        "name": "Nordic Bookshelf",
        "price": 6500,
        "category": "Storage",
        "material": "Acacia Wood & Matte Steel Frame",
        "dimensions": "90 cm (W) × 34 cm (D) × 175 cm (H)",
        "stock": 15,
        "description": "Five-tier open shelving unit ideal for organizing books, planters, framed photos, and living room decor.",
        "image": "https://images.unsplash.com/photo-1594620302200-9a762244a156?w=600",
        "images": [
            "https://images.unsplash.com/photo-1594620302200-9a762244a156?w=800",
            "https://images.unsplash.com/photo-1586023492125-27b2c045efd7?w=800",
            "https://images.unsplash.com/photo-1524758631624-e2822e304c36?w=800",
            "https://images.unsplash.com/photo-1616137466211-f939a420be84?w=800",
        ],
        "s3_key": "",
    },
    # --- 45 Additional Unique Furniture Products (total = 50) ---
    "velvet-sectional": _build_product(
        "velvet-sectional", "Velvet Sectional Sofa", 29500, "Living Room",
        "Performance Velvet & Hardwood Frame", "265 cm (W) × 155 cm (D) × 84 cm (H)", 6,
        "Spacious L-shaped sectional sofa with deep foam cushions designed for cozy movie nights and family lounging.",
        "photo-1493663284031-b7e3aefcae8e", ["photo-1503174971373-b1f69850bded", "photo-1550581190-9c1c48d21d6c", "photo-1585412727339-54e4bae3bbf9"],
    ),
    "leather-recliner": _build_product(
        "leather-recliner", "Classic Leather Recliner", 18500, "Living Room",
        "Vegan Leather & Steel Reclining Mechanism", "94 cm (W) × 96 cm (D) × 102 cm (H)", 9,
        "Plush single-seater recliner featuring smooth footrest extension and lumbar support for total relaxation.",
        "photo-1540574163026-643ea20ade25", ["photo-1615529182904-14819c35db37", "photo-1503174971373-b1f69850bded", "photo-1550581190-9c1c48d21d6c"],
    ),
    "accent-armchair": _build_product(
        "accent-armchair", "Linen Accent Armchair", 9200, "Living Room",
        "Solid Ash Wood & Woven Linen", "76 cm (W) × 78 cm (D) × 82 cm (H)", 14,
        "Statement mid-century armchair offering tailored comfort and warm wooden armrests for reading nooks.",
        "photo-1567016432779-094069958ea5", ["photo-1585412727339-54e4bae3bbf9", "photo-1615529182904-14819c35db37", "photo-1503174971373-b1f69850bded"],
    ),
    "scandi-lounge-chair": _build_product(
        "scandi-lounge-chair", "Scandi Lounge Chair", 7800, "Seating",
        "Bent Beechwood & Cotton Cushion", "68 cm (W) × 74 cm (D) × 79 cm (H)", 16,
        "Airy Scandinavian lounge chair combining curved timber lines with soft breathable seat padding.",
        "photo-1506439773649-6e0eb8cfb237", ["photo-1550581190-9c1c48d21d6c", "photo-1585412727339-54e4bae3bbf9", "photo-1615529182904-14819c35db37"],
    ),
    "minimalist-stool": _build_product(
        "minimalist-stool", "Minimalist Bar Stool", 2400, "Seating",
        "Solid Oak Seat & Powder-Coated Legs", "38 cm (W) × 38 cm (D) × 72 cm (H)", 32,
        "Sleek counter-height stool with ergonomic footrest ideal for breakfast bars and compact kitchens.",
        "photo-1519947486511-46149fa0a254", ["photo-1503174971373-b1f69850bded", "photo-1615529182904-14819c35db37", "photo-1550581190-9c1c48d21d6c"],
    ),
    "nordic-dining-chair": _build_product(
        "nordic-dining-chair", "Nordic Dining Chair", 3600, "Seating",
        "Walnut-Stained Oak & Molded Backrest", "49 cm (W) × 52 cm (D) × 81 cm (H)", 24,
        "Contoured dining chair crafted for long dinner conversations with lightweight durability.",
        "photo-1592078615290-033ee584e267", ["photo-1585412727339-54e4bae3bbf9", "photo-1503174971373-b1f69850bded", "photo-1615529182904-14819c35db37"],
    ),
    "solid-oak-table": _build_product(
        "solid-oak-table", "Solid Oak Dining Table", 16500, "Dining Room",
        "100% Solid White Oak", "180 cm (W) × 92 cm (D) × 76 cm (H)", 8,
        "Heirloom-grade solid oak table with natural matte oil finish that seats six comfortably.",
        "photo-1530018607912-eff2daa1bac4", ["photo-1550581190-9c1c48d21d6c", "photo-1615529182904-14819c35db37", "photo-1585412727339-54e4bae3bbf9"],
    ),
    "family-dining-set": _build_product(
        "family-dining-set", "Family Dining Table Set", 24900, "Dining Room",
        "Rubberwood Frame & Upholstered Seats", "160 cm (W) × 90 cm (D) × 75 cm (H)", 5,
        "Complete 6-piece dining ensemble uniting a sturdy rectangular table with matching cushioned chairs.",
        "photo-1577140917170-285929fb55b7", ["photo-1503174971373-b1f69850bded", "photo-1550581190-9c1c48d21d6c", "photo-1615529182904-14819c35db37"],
    ),
    "round-coffee-table": _build_product(
        "round-coffee-table", "Round Coffee Table", 5400, "Living Room",
        "Mango Wood Top & Hairpin Steel Legs", "85 cm (D) × 42 cm (H)", 19,
        "Compact circular center table bringing organic grain warmth to modern apartments.",
        "photo-1533090481720-856c6e3c1fdc", ["photo-1585412727339-54e4bae3bbf9", "photo-1503174971373-b1f69850bded", "photo-1550581190-9c1c48d21d6c"],
    ),
    "king-upholstered-bed": _build_product(
        "king-upholstered-bed", "King Upholstered Bed", 28900, "Bedroom",
        "Linen Fabric & Reinforced Timber Frame", "214 cm (L) × 192 cm (W) × 106 cm (H)", 6,
        "Hotel-inspired king bed with padded wingback headboard and noise-free slat support.",
        "photo-1540518614846-7eded433c457", ["photo-1615529182904-14819c35db37", "photo-1585412727339-54e4bae3bbf9", "photo-1503174971373-b1f69850bded"],
    ),
    "linen-platform-bed": _build_product(
        "linen-platform-bed", "Linen Low Platform Bed", 19800, "Bedroom",
        "Engineered Hardwood & Soft Boucle", "206 cm (L) × 166 cm (W) × 88 cm (H)", 9,
        "Low-profile modern bed wrapped in neutral textured upholstery for serene bedrooms.",
        "photo-1522771739844-6a9f6d5f14af", ["photo-1550581190-9c1c48d21d6c", "photo-1503174971373-b1f69850bded", "photo-1615529182904-14819c35db37"],
    ),
    "canopy-bedroom-set": _build_product(
        "canopy-bedroom-set", "Contemporary Canopy Bed", 34500, "Bedroom",
        "Matte Black Steel & Teak Accents", "212 cm (L) × 185 cm (W) × 205 cm (H)", 4,
        "Architectural four-poster canopy frame creating a dramatic, airy bedroom centerpiece.",
        "photo-1560185893-a55cbc8c57e8", ["photo-1585412727339-54e4bae3bbf9", "photo-1615529182904-14819c35db37", "photo-1550581190-9c1c48d21d6c"],
    ),
    "mustard-accent-chair": _build_product(
        "mustard-accent-chair", "Mustard Velvet Chair", 6900, "Seating",
        "Stain-Resistant Velvet & Oak Legs", "66 cm (W) × 70 cm (D) × 77 cm (H)", 13,
        "Bold pop-of-color accent seat that instantly energizes neutral living rooms and studies.",
        "photo-1586023492125-27b2c045efd7", ["photo-1503174971373-b1f69850bded", "photo-1585412727339-54e4bae3bbf9", "photo-1550581190-9c1c48d21d6c"],
    ),
    "executive-study-desk": _build_product(
        "executive-study-desk", "Executive Study Desk", 11200, "Home Office",
        "Walnut Veneer & Integrated Cable Tray", "140 cm (W) × 65 cm (D) × 75 cm (H)", 11,
        "Clean-lined work desk built with dual-monitor width and hidden wire management.",
        "photo-1524758631624-e2822e304c36", ["photo-1615529182904-14819c35db37", "photo-1503174971373-b1f69850bded", "photo-1585412727339-54e4bae3bbf9"],
    ),
    "rattan-side-table": _build_product(
        "rattan-side-table", "Rattan End Table", 3800, "Living Room",
        "Natural Cane & Teak Frame", "46 cm (W) × 46 cm (D) × 54 cm (H)", 22,
        "Handwoven cane side table ideal beside sofas or beds for lamps, mugs, and books.",
        "photo-1538688525198-9b88f6f53126", ["photo-1550581190-9c1c48d21d6c", "photo-1615529182904-14819c35db37", "photo-1503174971373-b1f69850bded"],
    ),
    "console-tv-unit": _build_product(
        "console-tv-unit", "Modern TV Media Unit", 12800, "Living Room",
        "Engineered Teak & Brass Handles", "165 cm (W) × 40 cm (D) × 52 cm (H)", 9,
        "Low-slung entertainment console accommodating up to 65-inch TVs with concealed storage.",
        "photo-1556228453-efd6c1ff04f6", ["photo-1585412727339-54e4bae3bbf9", "photo-1550581190-9c1c48d21d6c", "photo-1615529182904-14819c35db37"],
    ),
    "living-credenza": _build_product(
        "living-credenza", "Scandinavian Credenza", 14200, "Storage",
        "Oak Laminate & Soft-Close Hinges", "150 cm (W) × 42 cm (D) × 78 cm (H)", 8,
        "Versatile sideboard cabinet blending roomy shelving with timeless tapered legs.",
        "photo-1513694203232-719a280e022f", ["photo-1503174971373-b1f69850bded", "photo-1615529182904-14819c35db37", "photo-1585412727339-54e4bae3bbf9"],
    ),
    "fabric-loveseat": _build_product(
        "fabric-loveseat", "Compact Fabric Loveseat", 13400, "Living Room",
        "Poly-Linen Blend & Beech Legs", "148 cm (W) × 82 cm (D) × 80 cm (H)", 10,
        "Cozy 2-seater sofa tailored for studio apartments, offices, and intimate lounges.",
        "photo-1484101403633-562f891dc89a", ["photo-1550581190-9c1c48d21d6c", "photo-1585412727339-54e4bae3bbf9", "photo-1503174971373-b1f69850bded"],
    ),
    "minimal-bedside-table": _build_product(
        "minimal-bedside-table", "Minimalist Nightstand", 3400, "Bedroom",
        "Solid Pine & Matte White Drawer", "45 cm (W) × 40 cm (D) × 52 cm (H)", 25,
        "Compact bedside table featuring a smooth-glide drawer and open shelf for essentials.",
        "photo-1505691938895-1758d7feb511", ["photo-1615529182904-14819c35db37", "photo-1550581190-9c1c48d21d6c", "photo-1503174971373-b1f69850bded"],
    ),
    "studio-sofa-bed": _build_product(
        "studio-sofa-bed", "Convertible Sofa Bed", 21500, "Living Room",
        "Breathable Twill & Click-Clack Frame", "195 cm (W) × 92 cm (D) × 84 cm (H)", 7,
        "Space-saving 3-seater couch that effortlessly folds flat into a comfortable guest bed.",
        "photo-1554995207-c18c203602cb", ["photo-1585412727339-54e4bae3bbf9", "photo-1503174971373-b1f69850bded", "photo-1615529182904-14819c35db37"],
    ),
    "curved-boucle-chair": _build_product(
        "curved-boucle-chair", "Curved Boucle Chair", 8900, "Seating",
        "Cream Boucle & Kiln-Dried Frame", "72 cm (W) × 70 cm (D) × 76 cm (H)", 11,
        "Sculptural barrel armchair wrapped in tactile boucle fabric for elevated interiors.",
        "photo-1598300042247-d088f8ab3a91", ["photo-1550581190-9c1c48d21d6c", "photo-1615529182904-14819c35db37", "photo-1585412727339-54e4bae3bbf9"],
    ),
    "modern-club-chair": _build_product(
        "modern-club-chair", "Modern Club Chair", 9600, "Seating",
        "Microfiber Suede & Walnut Base", "79 cm (W) × 78 cm (D) × 81 cm (H)", 10,
        "Deep-seated lounge chair with gently flared arms engineered for effortless support.",
        "photo-1567538096630-e0c55bd6374c", ["photo-1503174971373-b1f69850bded", "photo-1550581190-9c1c48d21d6c", "photo-1585412727339-54e4bae3bbf9"],
    ),
    "oak-writing-desk": _build_product(
        "oak-writing-desk", "Oak Writing Desk", 7900, "Home Office",
        "White Oak Finish & Twin Drawers", "120 cm (W) × 55 cm (D) × 75 cm (H)", 14,
        "Slim study desk ideal for bedrooms and home offices, offering tidy drawer storage.",
        "photo-1581539250439-c96689b516dd", ["photo-1615529182904-14819c35db37", "photo-1503174971373-b1f69850bded", "photo-1550581190-9c1c48d21d6c"],
    ),
    "teak-coffee-table": _build_product(
        "teak-coffee-table", "Teak Slatted Coffee Table", 6800, "Living Room",
        "Solid Teak Wood", "110 cm (W) × 60 cm (D) × 44 cm (H)", 15,
        "Rectangular center table featuring a lower slatted shelf for magazines and trays.",
        "photo-1532372320572-cda25653a26d", ["photo-1585412727339-54e4bae3bbf9", "photo-1615529182904-14819c35db37", "photo-1550581190-9c1c48d21d6c"],
    ),
    "ergonomic-office-chair": _build_product(
        "ergonomic-office-chair", "Ergonomic Mesh Chair", 7400, "Home Office",
        "Breathable Mesh & Nylon Base", "64 cm (W) × 62 cm (D) × 118 cm (H)", 20,
        "Adjustable swivel desk chair with lumbar cradle, tilt lock, and smooth caster wheels.",
        "photo-1580480055273-228ff5388ef8", ["photo-1503174971373-b1f69850bded", "photo-1585412727339-54e4bae3bbf9", "photo-1615529182904-14819c35db37"],
    ),
    "brass-floor-lamp": _build_product(
        "brass-floor-lamp", "Brushed Brass Floor Lamp", 4200, "Decor & Lighting",
        "Brushed Brass Metal & Marble Base", "32 cm (D) × 162 cm (H)", 18,
        "Slender arched floor lamp casting warm ambient light next to sofas or reading chairs.",
        "photo-1507473885765-e6ed057f782c", ["photo-1550581190-9c1c48d21d6c", "photo-1503174971373-b1f69850bded", "photo-1585412727339-54e4bae3bbf9"],
    ),
    "pendant-dining-lamp": _build_product(
        "pendant-dining-lamp", "Sculptural Pendant Lamp", 3100, "Decor & Lighting",
        "Matte Aluminum & Braided Cord", "38 cm (D) × 28 cm (H)", 26,
        "Minimalist dome pendant fixture designed to frame dining tables and kitchen islands.",
        "photo-1513506003901-1e6a229e2d15", ["photo-1615529182904-14819c35db37", "photo-1550581190-9c1c48d21d6c", "photo-1503174971373-b1f69850bded"],
    ),
    "architect-work-desk": _build_product(
        "architect-work-desk", "Architect Drafting Desk", 13900, "Home Office",
        "Powder-Coated Steel & Birch Top", "150 cm (W) × 70 cm (D) × 76 cm (H)", 8,
        "Industrial-style spacious studio table built for creative professionals and remote work.",
        "photo-1518455027359-f3f8164ba6bd", ["photo-1585412727339-54e4bae3bbf9", "photo-1615529182904-14819c35db37", "photo-1550581190-9c1c48d21d6c"],
    ),
    "sliding-wardrobe": _build_product(
        "sliding-wardrobe", "2-Door Sliding Wardrobe", 26500, "Bedroom",
        "Engineered Wood & Anti-Warp Tracks", "160 cm (W) × 60 cm (D) × 210 cm (H)", 5,
        "Modern bedroom closet with hanging rail, adjustable shelves, and smooth sliding doors.",
        "photo-1595428774223-ef52624120d2", ["photo-1503174971373-b1f69850bded", "photo-1585412727339-54e4bae3bbf9", "photo-1615529182904-14819c35db37"],
    ),
    "chest-of-drawers": _build_product(
        "chest-of-drawers", "6-Drawer Chest Unit", 10900, "Storage",
        "Solid Sheesham & Metal Runners", "120 cm (W) × 45 cm (D) × 85 cm (H)", 11,
        "Spacious wide dresser offering six deep drawers for neatly folded clothes and linens.",
        "photo-1595515106969-1ce29566ff1c", ["photo-1550581190-9c1c48d21d6c", "photo-1503174971373-b1f69850bded", "photo-1615529182904-14819c35db37"],
    ),
    "minimalist-tv-console": _build_product(
        "minimalist-tv-console", "Floating Media Console", 9400, "Storage",
        "Laminated Oak & Concealed Brackets", "180 cm (W) × 34 cm (D) × 30 cm (H)", 12,
        "Wall-mounted entertainment shelf keeping floor space clear and living rooms uncluttered.",
        "photo-1616486338812-3dadae4b4ace", ["photo-1585412727339-54e4bae3bbf9", "photo-1550581190-9c1c48d21d6c", "photo-1503174971373-b1f69850bded"],
    ),
    "wall-mirror-console": _build_product(
        "wall-mirror-console", "Framed Dressing Mirror", 4800, "Decor & Lighting",
        "Solid Ash Frame & HD Glass", "60 cm (W) × 165 cm (H)", 17,
        "Full-length leaning mirror brightening bedrooms and amplifying natural light.",
        "photo-1615873968403-89e068629265", ["photo-1615529182904-14819c35db37", "photo-1585412727339-54e4bae3bbf9", "photo-1503174971373-b1f69850bded"],
    ),
    "modern-dresser": _build_product(
        "modern-dresser", "Vanity Dressing Table", 12400, "Bedroom",
        "MDF Veneer & Cushioned Stool", "105 cm (W) × 44 cm (D) × 138 cm (H)", 8,
        "Elegant vanity setup with divided jewelry drawers, mirror, and matching padded stool.",
        "photo-1618221195710-dd6b41faaea6", ["photo-1550581190-9c1c48d21d6c", "photo-1615529182904-14819c35db37", "photo-1585412727339-54e4bae3bbf9"],
    ),
    "tufted-headboard-bed": _build_product(
        "tufted-headboard-bed", "Tufted Storage Queen Bed", 27200, "Bedroom",
        "Hydraulic Storage & Velvet Headboard", "210 cm (L) × 164 cm (W) × 112 cm (H)", 6,
        "Refined queen bed with easy-lift hydraulic under-bed storage for extra quilts and pillows.",
        "photo-1616594039964-ae9021a400a0", ["photo-1503174971373-b1f69850bded", "photo-1550581190-9c1c48d21d6c", "photo-1615529182904-14819c35db37"],
    ),
    "corner-bookshelf": _build_product(
        "corner-bookshelf", "Modular Corner Rack", 5900, "Storage",
        "Acacia Shelves & Matte Iron", "70 cm (W) × 70 cm (D) × 165 cm (H)", 16,
        "Clever corner storage tower maximizing unused vertical space for books and collectibles.",
        "photo-1616137466211-f939a420be84", ["photo-1585412727339-54e4bae3bbf9", "photo-1503174971373-b1f69850bded", "photo-1550581190-9c1c48d21d6c"],
    ),
    "designer-living-set": _build_product(
        "designer-living-set", "Designer Living Room Suite", 42000, "Living Room",
        "Solid Teak, Linen & Marble Top", "3-Seater + Chair + Center Table", 3,
        "Curated coordinated living room bundle designed to furnish an entire lounge instantly.",
        "photo-1600210492486-724fe5c67fb0", ["photo-1615529182904-14819c35db37", "photo-1585412727339-54e4bae3bbf9", "photo-1503174971373-b1f69850bded"],
    ),
    "patio-garden-bench": _build_product(
        "patio-garden-bench", "Weatherproof Garden Bench", 8200, "Outdoor",
        "Treated Eucalyptus & Cast Iron", "130 cm (W) × 56 cm (D) × 85 cm (H)", 12,
        "Durable outdoor bench sealed against sun and rain for porches, verandas, and gardens.",
        "photo-1600585154340-be6161a56a0c", ["photo-1550581190-9c1c48d21d6c", "photo-1615529182904-14819c35db37", "photo-1503174971373-b1f69850bded"],
    ),
    "balcony-lounge-set": _build_product(
        "balcony-lounge-set", "Balcony Lounge Set", 15800, "Outdoor",
        "All-Weather Wicker & Tempered Glass", "2 Armchairs + Side Table", 7,
        "Relaxed balcony bistro combo crafted with UV-resistant wicker and washable cushions.",
        "photo-1600607687939-ce8a6c25118c", ["photo-1585412727339-54e4bae3bbf9", "photo-1550581190-9c1c48d21d6c", "photo-1615529182904-14819c35db37"],
    ),
    "woven-accent-rug": _build_product(
        "woven-accent-rug", "Handwoven Wool Area Rug", 5200, "Decor & Lighting",
        "Natural Jute & Cotton Blend", "150 cm × 240 cm", 21,
        "Textured neutral woven rug that grounds seating areas with warmth and subtle pattern.",
        "photo-1583847268964-b28dc8f51f92", ["photo-1503174971373-b1f69850bded", "photo-1585412727339-54e4bae3bbf9", "photo-1615529182904-14819c35db37"],
    ),
    "six-seater-dining": _build_product(
        "six-seater-dining", "Walnut 6-Seater Dining Table", 19200, "Dining Room",
        "Walnut Veneer & Solid Rubberwood", "185 cm (W) × 95 cm (D) × 76 cm (H)", 6,
        "Generously proportioned walnut dining table tailored for family feasts and entertaining.",
        "photo-1549488344-1f9b8d2bd1f3", ["photo-1550581190-9c1c48d21d6c", "photo-1503174971373-b1f69850bded", "photo-1585412727339-54e4bae3bbf9"],
    ),
    "planter-stand-trio": _build_product(
        "planter-stand-trio", "Indoor Planter Stand Trio", 2900, "Decor & Lighting",
        "Bamboo Stands & Ceramic Pots", "25 / 32 / 40 cm Heights", 30,
        "Set of three elevated ceramic planter stands bringing crisp botanical style indoors.",
        "photo-1501045661006-fcebe0257c3f", ["photo-1615529182904-14819c35db37", "photo-1550581190-9c1c48d21d6c", "photo-1503174971373-b1f69850bded"],
    ),
    "kitchen-island-cart": _build_product(
        "kitchen-island-cart", "Rolling Kitchen Island", 14800, "Dining Room",
        "Butcher Block Wood & Locking Casters", "115 cm (W) × 52 cm (D) × 90 cm (H)", 9,
        "Mobile prep island featuring extra countertop space, wine rack, and utensil drawers.",
        "photo-1556911220-bff31c812dba", ["photo-1585412727339-54e4bae3bbf9", "photo-1615529182904-14819c35db37", "photo-1550581190-9c1c48d21d6c"],
    ),
    "breakfast-bar-set": _build_product(
        "breakfast-bar-set", "Breakfast Bar Table Set", 11900, "Dining Room",
        "Solid Pine Top & Matte Steel", "120 cm (W) × 50 cm (D) × 95 cm (H)", 10,
        "High-top cafe table paired with two tuck-under stools built for modern compact kitchens.",
        "photo-1556912172-45b7abe8b7e1", ["photo-1503174971373-b1f69850bded", "photo-1585412727339-54e4bae3bbf9", "photo-1615529182904-14819c35db37"],
    ),
    "bakers-storage-rack": _build_product(
        "bakers-storage-rack", "5-Tier Bakers Storage Rack", 7200, "Storage",
        "Industrial Steel & Rustic Oak", "84 cm (W) × 40 cm (D) × 170 cm (H)", 14,
        "Multi-purpose kitchen and pantry rack holding appliances, jars, cookware, and baskets.",
        "photo-1565538810643-b5bdb714032a", ["photo-1550581190-9c1c48d21d6c", "photo-1503174971373-b1f69850bded", "photo-1615529182904-14819c35db37"],
    ),
    "outdoor-bistro-set": _build_product(
        "outdoor-bistro-set", "Folding Outdoor Bistro Set", 6700, "Outdoor",
        "Acacia Wood & Galvanized Hardware", "60 cm Round Table + 2 Folding Chairs", 16,
        "Easy-fold wooden patio set ideal for morning coffee on sunny terraces and lawns.",
        "photo-1544457070-4cd773b4d71e", ["photo-1585412727339-54e4bae3bbf9", "photo-1550581190-9c1c48d21d6c", "photo-1615529182904-14819c35db37"],
    ),
}


# -------------------------------------------------------
# Data Conversion Helpers (DynamoDB <-> JSON-safe Python)
# -------------------------------------------------------

def now_timestamp():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def to_dynamodb_value(value):
    """Convert Python floats/nested containers into DynamoDB-compatible types."""
    if isinstance(value, bool):
        return value
    if isinstance(value, float):
        return Decimal(str(value))
    if isinstance(value, dict):
        return {k: to_dynamodb_value(v) for k, v in value.items()}
    if isinstance(value, list):
        return [to_dynamodb_value(v) for v in value]
    return value


def from_dynamodb_value(value):
    """Convert DynamoDB Decimal objects back to clean int/float for JSON & Jinja."""
    if isinstance(value, Decimal):
        if value % 1 == 0:
            return int(value)
        return float(value)
    if isinstance(value, dict):
        return {k: from_dynamodb_value(v) for k, v in value.items()}
    if isinstance(value, list):
        return [from_dynamodb_value(v) for v in value]
    return value


def get_demo_data_path():
    return os.environ.get("DEMO_DATA_PATH", os.path.join(INSTANCE_DIR, "demo_data.json"))


# -------------------------------------------------------
# AWS Mode Detection & Boto3 Resource Clients
# (Uses default credential provider chain — IAM Role on EC2)
# -------------------------------------------------------

_dynamodb_resource = None
_sns_client = None
_s3_client = None
_runtime_mode = None  # "aws" or "local_demo"
_runtime_mode_reason = ""
_store_lock = threading.Lock()


def _init_aws_clients():
    """Attempt to initialize Boto3 DynamoDB, SNS, and S3 clients via default credential chain."""
    global _dynamodb_resource, _sns_client, _s3_client
    if not BOTO3_AVAILABLE:
        return False, "boto3 package is not installed."

    try:
        # Uses IAM Role / Instance Profile on EC2, or local AWS config chain — NEVER hardcoded keys
        session_boto = boto3.Session(region_name=AWS_REGION)
        credentials = session_boto.get_credentials()
        if credentials is None:
            return False, "No AWS credentials/IAM instance profile detected; using Local Demo Mode."

        _dynamodb_resource = session_boto.resource("dynamodb", region_name=AWS_REGION)
        _sns_client = session_boto.client("sns", region_name=AWS_REGION)
        _s3_client = session_boto.client("s3", region_name=AWS_REGION)

        # Quick lightweight probe to confirm the primary products table is reachable
        table = _dynamodb_resource.Table(TABLE_NAMES["products"])
        table.load()
        return True, f"Connected to Amazon DynamoDB in {AWS_REGION}"
    except NoCredentialsError:
        return False, "No AWS credentials found; using Local Demo Mode."
    except ClientError as exc:
        code = exc.response.get("Error", {}).get("Code", "ClientError")
        return False, f"DynamoDB table check failed ({code}); using Local Demo Mode."
    except BotoCoreError as exc:
        return False, f"AWS connection unavailable ({type(exc).__name__}); using Local Demo Mode."
    except Exception as exc:
        return False, f"AWS initialization skipped ({type(exc).__name__}); using Local Demo Mode."


def get_runtime_mode():
    """Return ('aws' or 'local_demo', reason_string). Re-evaluates cleanly if configured."""
    global _runtime_mode, _runtime_mode_reason
    if _runtime_mode is not None:
        return _runtime_mode, _runtime_mode_reason

    if APP_MODE_CONFIG == "local":
        _runtime_mode = "local_demo"
        _runtime_mode_reason = "APP_MODE=local (persistent JSON storage in instance/demo_data.json)"
        return _runtime_mode, _runtime_mode_reason

    ok, reason = _init_aws_clients()
    if ok:
        _runtime_mode = "aws"
        _runtime_mode_reason = reason
    elif APP_MODE_CONFIG == "aws":
        _runtime_mode = "local_demo"
        _runtime_mode_reason = f"APP_MODE=aws requested, but unavailable: {reason}"
        logger.warning(_runtime_mode_reason)
    else:
        _runtime_mode = "local_demo"
        _runtime_mode_reason = reason
        logger.info("Running FurnishFusion in Local Demo Mode: %s", reason)

    return _runtime_mode, _runtime_mode_reason


def is_aws_mode():
    mode, _ = get_runtime_mode()
    return mode == "aws"


def get_dynamo_table(alias):
    return _dynamodb_resource.Table(TABLE_NAMES[alias])


# -------------------------------------------------------
# Local Demo Mode Persistent JSON Store (instance/demo_data.json)
# -------------------------------------------------------

def _default_demo_payload():
    return {
        "meta": {
            "project": "FurnishFusion",
            "mode": "local_demo",
            "description": "Persistent local demo storage mirroring the 5 Amazon DynamoDB tables.",
            "seeded_at": now_timestamp(),
        },
        "users": {},
        "products": json.loads(json.dumps(DEFAULT_PRODUCTS)),
        "addresses": {},
        "orders": {},
        "notifications": [],
    }


def _ensure_demo_file():
    path = get_demo_data_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if not os.path.exists(path):
        _write_demo_data(_default_demo_payload())


def _read_demo_data():
    _ensure_demo_file()
    path = get_demo_data_path()
    with open(path, "r", encoding="utf-8") as handle:
        data = json.load(handle)

    # Ensure required top-level buckets always exist
    changed = False
    for bucket, default in (
        ("users", {}),
        ("products", json.loads(json.dumps(DEFAULT_PRODUCTS))),
        ("addresses", {}),
        ("orders", {}),
        ("notifications", []),
    ):
        if bucket not in data:
            data[bucket] = default
            changed = True

    # Non-destructive catalog upgrade: merge any new default products without touching existing records
    for pid, pdata in DEFAULT_PRODUCTS.items():
        if pid not in data["products"]:
            data["products"][pid] = json.loads(json.dumps(pdata))
            changed = True

    if changed:
        _write_demo_data(data)
    return data


def _write_demo_data(data):
    path = get_demo_data_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    # Atomic write prevents partial/corrupt JSON files across restarts
    fd, tmp_path = tempfile.mkstemp(prefix="ff_demo_", suffix=".json", dir=os.path.dirname(path))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2, ensure_ascii=False)
        os.replace(tmp_path, path)
    finally:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass


# -------------------------------------------------------
# Repository Layer: Unified CRUD for DynamoDB & Local Demo Mode
# -------------------------------------------------------

def generate_id(prefix, length=8):
    alphabet = string.ascii_uppercase + string.digits
    return f"{prefix}-{''.join(secrets.choice(alphabet) for _ in range(length))}"


def generate_unique_order_id():
    """Generate a unique human-readable Order ID like FF-20261222-A7K9X2."""
    date_part = datetime.now().strftime("%Y%m%d")
    alphabet = string.ascii_uppercase + string.digits
    for _ in range(25):
        candidate = f"FF-{date_part}-{''.join(secrets.choice(alphabet) for _ in range(6))}"
        if not repo_get_order_raw(candidate):
            return candidate
    return f"FF-{date_part}-{secrets.token_hex(4).upper()}"


# --- Products CRUD ---

def resolve_product_image_url(product):
    """
    Resolve the primary product image URL:
      1. If product has an s3_key and S3_PUBLIC_BASE_URL is configured -> CloudFront/public S3 URL.
      2. If product has an s3_key and S3 client + bucket are active with presigned URLs -> signed HTTPS URL.
      3. If product has an s3_key and S3_BUCKET_NAME is set -> standard S3 object URL.
      4. Fallback -> product's verified unique Unsplash image URL (works in Local Demo Mode).
    """
    s3_key = (product.get("s3_key") or "").strip()
    if s3_key:
        if S3_PUBLIC_BASE_URL:
            return f"{S3_PUBLIC_BASE_URL}/{s3_key.lstrip('/')}"
        if S3_BUCKET_NAME and _s3_client is not None and S3_USE_PRESIGNED_URLS:
            try:
                return _s3_client.generate_presigned_url(
                    "get_object",
                    Params={"Bucket": S3_BUCKET_NAME, "Key": s3_key},
                    ExpiresIn=3600,
                )
            except (ClientError, BotoCoreError) as exc:
                logger.warning("Could not sign S3 URL for %s: %s", s3_key, exc)
        if S3_BUCKET_NAME:
            return f"https://{S3_BUCKET_NAME}.s3.{AWS_REGION}.amazonaws.com/{s3_key.lstrip('/')}"

    images = product.get("images") or []
    return product.get("image") or (images[0] if images else "")


def apply_resolved_images(product):
    """Attach resolved primary URL without mutating the stored source list unexpectedly."""
    item = dict(product)
    imgs = list(item.get("images") or ([item["image"]] if item.get("image") else []))
    resolved = resolve_product_image_url(item)
    item["image"] = resolved
    if resolved and (not imgs or item.get("s3_key")):
        item["images"] = [resolved] + [u for u in imgs if u != resolved]
    else:
        item["images"] = imgs
    item.setdefault("stock", 10)
    item.setdefault("category", "Furniture")
    return item


def upload_product_image(file_bytes, product_id, ext, content_type):
    """Upload a furniture image to AWS S3 (when configured) or static/images/products locally."""
    safe_pid = re.sub(r"[^a-z0-9_-]", "", product_id.lower()) or "product"
    object_key = f"{S3_IMAGES_PREFIX}{safe_pid}.{ext}"

    if is_aws_mode() and S3_BUCKET_NAME and _s3_client is not None:
        _s3_client.put_object(
            Bucket=S3_BUCKET_NAME,
            Key=object_key,
            Body=file_bytes,
            ContentType=content_type,
        )
        return {"storage": "aws_s3", "s3_key": object_key, "local_url": ""}

    # Local fallback saves cleanly inside static/images/products/
    local_dir = os.path.join(BASE_DIR, "static", "images", "products")
    os.makedirs(local_dir, exist_ok=True)
    local_filename = f"{safe_pid}.{ext}"
    with open(os.path.join(local_dir, local_filename), "wb") as out:
        out.write(file_bytes)
    return {"storage": "local", "s3_key": "", "local_url": f"/static/images/products/{local_filename}"}


def repo_list_products(category=None, search_query=None):
    if is_aws_mode():
        try:
            resp = get_dynamo_table("products").scan()
            items = [from_dynamodb_value(item) for item in resp.get("Items", [])]
            while "LastEvaluatedKey" in resp:
                resp = get_dynamo_table("products").scan(ExclusiveStartKey=resp["LastEvaluatedKey"])
                items.extend(from_dynamodb_value(item) for item in resp.get("Items", []))
        except (ClientError, BotoCoreError) as exc:
            logger.error("DynamoDB product scan error: %s", exc)
            raise
    else:
        with _store_lock:
            data = _read_demo_data()
            items = list(data["products"].values())

    # Normalize, resolve S3 image URLs & filter
    normalized = []
    for raw_item in items:
        pid = raw_item.get("product_id")
        if not pid:
            continue
        item = apply_resolved_images(raw_item)
        if category and category.lower() != "all" and item.get("category", "").lower() != category.lower():
            continue
        if search_query:
            q = search_query.lower()
            haystack = f"{item.get('name', '')} {item.get('description', '')} {item.get('category', '')} {item.get('material', '')}".lower()
            if q not in haystack:
                continue
        normalized.append(item)

    normalized.sort(key=lambda p: (0 if p["product_id"] in ("sofa", "chair", "table") else 1, p.get("name", "")))
    return normalized


def repo_get_products_map():
    return {p["product_id"]: p for p in repo_list_products()}


def repo_get_product(product_id):
    if is_aws_mode():
        try:
            resp = get_dynamo_table("products").get_item(Key={"product_id": product_id})
            item = resp.get("Item")
            return apply_resolved_images(from_dynamodb_value(item)) if item else None
        except (ClientError, BotoCoreError) as exc:
            logger.error("DynamoDB get_product error: %s", exc)
            raise
    else:
        with _store_lock:
            data = _read_demo_data()
            item = data["products"].get(product_id)
            return apply_resolved_images(item) if item else None


def repo_save_product(product_data):
    product_data["updated_at"] = now_timestamp()
    product_data.setdefault("created_at", now_timestamp())
    if is_aws_mode():
        try:
            get_dynamo_table("products").put_item(Item=to_dynamodb_value(product_data))
        except (ClientError, BotoCoreError) as exc:
            logger.error("DynamoDB save_product error: %s", exc)
            raise
    else:
        with _store_lock:
            data = _read_demo_data()
            data["products"][product_data["product_id"]] = product_data
            _write_demo_data(data)
    return product_data


def repo_delete_product(product_id):
    existing = repo_get_product(product_id)
    if not existing:
        return False
    if is_aws_mode():
        try:
            get_dynamo_table("products").delete_item(Key={"product_id": product_id})
        except (ClientError, BotoCoreError) as exc:
            logger.error("DynamoDB delete_product error: %s", exc)
            raise
    else:
        with _store_lock:
            data = _read_demo_data()
            data["products"].pop(product_id, None)
            _write_demo_data(data)
    return True


# --- Users CRUD ---

def repo_get_user_by_id(user_id):
    if not user_id:
        return None
    if is_aws_mode():
        try:
            resp = get_dynamo_table("users").get_item(Key={"user_id": str(user_id)})
            item = resp.get("Item")
            return from_dynamodb_value(item) if item else None
        except (ClientError, BotoCoreError) as exc:
            logger.error("DynamoDB get_user_by_id error: %s", exc)
            raise
    else:
        with _store_lock:
            data = _read_demo_data()
            return data["users"].get(str(user_id))


def repo_get_user_by_email(email):
    target = (email or "").strip().lower()
    if not target:
        return None
    if is_aws_mode():
        try:
            resp = get_dynamo_table("users").scan(
                FilterExpression=Attr("email").eq(target),
            )
            items = resp.get("Items", [])
            return from_dynamodb_value(items[0]) if items else None
        except (ClientError, BotoCoreError) as exc:
            logger.error("DynamoDB get_user_by_email error: %s", exc)
            raise
    else:
        with _store_lock:
            data = _read_demo_data()
            for user in data["users"].values():
                if (user.get("email") or "").lower() == target:
                    return user
            return None


def repo_get_user_by_phone_or_uid(firebase_uid, phone):
    if is_aws_mode():
        try:
            resp = get_dynamo_table("users").scan(
                FilterExpression=Attr("firebase_uid").eq(firebase_uid) | Attr("phone").eq(phone),
            )
            items = resp.get("Items", [])
            return from_dynamodb_value(items[0]) if items else None
        except (ClientError, BotoCoreError) as exc:
            logger.error("DynamoDB get_user_by_phone error: %s", exc)
            raise
    else:
        with _store_lock:
            data = _read_demo_data()
            for user in data["users"].values():
                if user.get("firebase_uid") == firebase_uid or (phone and user.get("phone") == phone):
                    return user
            return None


def repo_create_email_user(name, email, password_hash, phone="", firebase_uid=""):
    clean_email = email.strip().lower()
    if repo_get_user_by_email(clean_email):
        return None

    user = {
        "user_id": generate_id("USR", 8),
        "auth_type": "otp_email" if phone else "email",
        "name": name.strip(),
        "email": clean_email,
        "phone": phone or "",
        "firebase_uid": firebase_uid or "",
        "password_hash": password_hash,
        "created_at": now_timestamp(),
    }

    if is_aws_mode():
        get_dynamo_table("users").put_item(Item=to_dynamodb_value(user))
    else:
        with _store_lock:
            data = _read_demo_data()
            data["users"][user["user_id"]] = user
            _write_demo_data(data)
    return user


def repo_link_phone_to_user(user_id, phone, firebase_uid=""):
    """Attach a verified OTP mobile number to an email/password account."""
    user = repo_get_user_by_id(user_id)
    if not user:
        return None
    updated = False
    if phone and user.get("phone") != phone:
        user["phone"] = phone
        updated = True
    if firebase_uid and user.get("firebase_uid") != firebase_uid:
        user["firebase_uid"] = firebase_uid
        updated = True
    if updated:
        if is_aws_mode():
            get_dynamo_table("users").put_item(Item=to_dynamodb_value(user))
        else:
            with _store_lock:
                data = _read_demo_data()
                data["users"][user["user_id"]] = user
                _write_demo_data(data)
    return user


def repo_get_or_create_phone_user(firebase_uid, phone):
    existing = repo_get_user_by_phone_or_uid(firebase_uid, phone)
    if existing:
        if not existing.get("firebase_uid"):
            existing["firebase_uid"] = firebase_uid
            if is_aws_mode():
                get_dynamo_table("users").put_item(Item=to_dynamodb_value(existing))
            else:
                with _store_lock:
                    data = _read_demo_data()
                    data["users"][existing["user_id"]] = existing
                    _write_demo_data(data)
        return existing

    display_name = f"Customer ({phone[-4:]})" if len(phone) >= 4 else "Customer"
    user = {
        "user_id": generate_id("USR", 8),
        "auth_type": "phone",
        "name": display_name,
        "email": "",
        "phone": phone,
        "firebase_uid": firebase_uid,
        "password_hash": "",
        "created_at": now_timestamp(),
    }

    if is_aws_mode():
        get_dynamo_table("users").put_item(Item=to_dynamodb_value(user))
    else:
        with _store_lock:
            data = _read_demo_data()
            data["users"][user["user_id"]] = user
            _write_demo_data(data)
    return user


# --- Delivery Addresses CRUD ---

def repo_get_address(user_id):
    if is_aws_mode():
        try:
            resp = get_dynamo_table("addresses").get_item(Key={"user_id": str(user_id)})
            item = resp.get("Item")
            return from_dynamodb_value(item) if item else None
        except (ClientError, BotoCoreError) as exc:
            logger.error("DynamoDB get_address error: %s", exc)
            raise
    else:
        with _store_lock:
            data = _read_demo_data()
            return data["addresses"].get(str(user_id))


def repo_save_address(user_id, address_data):
    record = {
        "user_id": str(user_id),
        "full_name": address_data["full_name"],
        "phone": address_data["phone"],
        "street": address_data["street"],
        "landmark": address_data.get("landmark", ""),
        "city": address_data["city"],
        "state": address_data["state"],
        "pincode": address_data["pincode"],
        "updated_at": now_timestamp(),
    }
    if is_aws_mode():
        get_dynamo_table("addresses").put_item(Item=to_dynamodb_value(record))
    else:
        with _store_lock:
            data = _read_demo_data()
            data["addresses"][str(user_id)] = record
            _write_demo_data(data)
    return record


# --- Orders CRUD ---

def repo_get_order_raw(order_id):
    if is_aws_mode():
        resp = get_dynamo_table("orders").get_item(Key={"order_id": str(order_id)})
        item = resp.get("Item")
        return from_dynamodb_value(item) if item else None
    else:
        with _store_lock:
            data = _read_demo_data()
            return data["orders"].get(str(order_id))


def repo_get_order(order_id, user_id):
    order = repo_get_order_raw(order_id)
    if not order or str(order.get("user_id")) != str(user_id):
        return None
    return order


def repo_list_orders_by_user(user_id):
    if is_aws_mode():
        try:
            resp = get_dynamo_table("orders").scan(
                FilterExpression=Attr("user_id").eq(str(user_id)),
            )
            orders = [from_dynamodb_value(item) for item in resp.get("Items", [])]
            while "LastEvaluatedKey" in resp:
                resp = get_dynamo_table("orders").scan(
                    FilterExpression=Attr("user_id").eq(str(user_id)),
                    ExclusiveStartKey=resp["LastEvaluatedKey"],
                )
                orders.extend(from_dynamodb_value(item) for item in resp.get("Items", []))
        except (ClientError, BotoCoreError) as exc:
            logger.error("DynamoDB list_orders error: %s", exc)
            raise
    else:
        with _store_lock:
            data = _read_demo_data()
            orders = [
                order for order in data["orders"].values()
                if str(order.get("user_id")) == str(user_id)
            ]

    orders.sort(key=lambda o: o.get("created_at", ""), reverse=True)
    return orders


def repo_create_order(user_id, customer_email, address_data, payment_method, cart_items, total_amount):
    order_id = generate_unique_order_id()
    order_items = [
        {
            "product_id": item["product_id"],
            "product_name": item["name"],
            "price": int(item["price"]),
            "quantity": int(item["quantity"]),
            "image": item.get("image", ""),
        }
        for item in cart_items
    ]

    order = {
        "order_id": order_id,
        "user_id": str(user_id),
        "customer_name": address_data["full_name"],
        "customer_phone": address_data["phone"],
        "customer_email": customer_email or "",
        "street": address_data["street"],
        "landmark": address_data.get("landmark", ""),
        "city": address_data["city"],
        "state": address_data["state"],
        "pincode": address_data["pincode"],
        "payment_method": payment_method,
        "total_amount": int(total_amount),
        "status": "Confirmed",
        "order_items": order_items,
        "created_at": now_timestamp(),
        "updated_at": now_timestamp(),
    }

    if is_aws_mode():
        get_dynamo_table("orders").put_item(Item=to_dynamodb_value(order))
    else:
        with _store_lock:
            data = _read_demo_data()
            data["orders"][order_id] = order
            _write_demo_data(data)

    return order


def repo_update_order_status(order_id, user_id, new_status):
    order = repo_get_order(order_id, user_id)
    if not order:
        return None
    order["status"] = new_status
    order["updated_at"] = now_timestamp()

    if is_aws_mode():
        get_dynamo_table("orders").update_item(
            Key={"order_id": order_id},
            UpdateExpression="SET #s = :status, updated_at = :updated_at",
            ExpressionAttributeNames={"#s": "status"},
            ExpressionAttributeValues={
                ":status": new_status,
                ":updated_at": order["updated_at"],
            },
        )
    else:
        with _store_lock:
            data = _read_demo_data()
            data["orders"][order_id] = order
            _write_demo_data(data)

    return order


def repo_delete_order(order_id, user_id):
    order = repo_get_order(order_id, user_id)
    if not order:
        return False
    if is_aws_mode():
        get_dynamo_table("orders").delete_item(Key={"order_id": order_id})
    else:
        with _store_lock:
            data = _read_demo_data()
            data["orders"].pop(order_id, None)
            _write_demo_data(data)
    return True


# -------------------------------------------------------
# Amazon SNS Notification Integration (AWS Mode + Local Simulation)
# -------------------------------------------------------

def send_sns_notification(user_id, event_type, subject, message, metadata=None):
    """
    Publish an order notification to Amazon SNS in AWS mode,
    or simulate and persist it in instance/demo_data.json in Local Demo Mode.
    """
    notification_id = f"{datetime.now().strftime('%Y%m%d%H%M%S')}-{secrets.token_hex(3).upper()}"
    record = {
        "user_id": str(user_id),
        "notification_id": notification_id,
        "event_type": event_type,
        "subject": subject,
        "message": message,
        "metadata": metadata or {},
        "channel": "amazon_sns",
        "aws_message_id": "",
        "delivery_status": "simulated_local",
        "mode": "local_demo",
        "created_at": now_timestamp(),
    }

    if is_aws_mode() and SNS_TOPIC_ARN and _sns_client is not None:
        try:
            response = _sns_client.publish(
                TopicArn=SNS_TOPIC_ARN,
                Subject=subject[:100],
                Message=message,
                MessageAttributes={
                    "event_type": {
                        "DataType": "String",
                        "StringValue": event_type,
                    }
                },
            )
            record["aws_message_id"] = response.get("MessageId", "")
            record["delivery_status"] = "published_to_sns"
            record["mode"] = "aws"
            logger.info("SNS published (%s): MessageId=%s", event_type, record["aws_message_id"])
        except (ClientError, BotoCoreError) as exc:
            record["delivery_status"] = f"sns_error: {type(exc).__name__}"
            record["mode"] = "aws"
            logger.error("Amazon SNS publish failed: %s", exc)
    else:
        logger.info("[LOCAL SNS SIMULATION] %s | %s | %s", event_type, subject, message)

    # Persist notification log in DynamoDB or Local Demo JSON
    try:
        if is_aws_mode():
            get_dynamo_table("notifications").put_item(Item=to_dynamodb_value(record))
        else:
            with _store_lock:
                data = _read_demo_data()
                data["notifications"].insert(0, record)
                data["notifications"] = data["notifications"][:200]
                _write_demo_data(data)
    except Exception as exc:
        logger.warning("Could not persist notification log: %s", exc)

    return record


def repo_list_notifications(user_id):
    if is_aws_mode():
        try:
            resp = get_dynamo_table("notifications").query(
                KeyConditionExpression=Key("user_id").eq(str(user_id)),
                ScanIndexForward=False,
                Limit=50,
            )
            return [from_dynamodb_value(item) for item in resp.get("Items", [])]
        except (ClientError, BotoCoreError) as exc:
            logger.error("DynamoDB list_notifications error: %s", exc)
            return []
    else:
        with _store_lock:
            data = _read_demo_data()
            items = [
                n for n in data["notifications"]
                if str(n.get("user_id")) == str(user_id)
            ]
            items.sort(key=lambda n: n.get("created_at", ""), reverse=True)
            return items[:50]


# -------------------------------------------------------
# Firebase Admin SDK Setup (for REAL Phone OTP verification)
# -------------------------------------------------------

firebase_admin_ready = False
firebase_auth_module = None


def init_firebase_admin():
    """Initialize Firebase Admin SDK only when real credentials and package exist."""
    global firebase_admin_ready, firebase_auth_module
    if firebase_admin_ready:
        return True

    cred_path = os.environ.get("FIREBASE_SERVICE_ACCOUNT_PATH", "serviceAccountKey.json")
    if not os.path.isabs(cred_path):
        cred_path = os.path.join(BASE_DIR, cred_path)

    if not os.path.exists(cred_path):
        return False

    try:
        import firebase_admin
        from firebase_admin import auth as fb_auth
        from firebase_admin import credentials

        if not firebase_admin._apps:
            cred = credentials.Certificate(cred_path)
            firebase_admin.initialize_app(cred)

        firebase_auth_module = fb_auth
        firebase_admin_ready = True
        return True
    except Exception:
        return False


def get_firebase_web_config():
    return {
        "apiKey": os.environ.get("FIREBASE_API_KEY", "").strip(),
        "authDomain": os.environ.get("FIREBASE_AUTH_DOMAIN", "").strip(),
        "projectId": os.environ.get("FIREBASE_PROJECT_ID", "").strip(),
        "storageBucket": os.environ.get("FIREBASE_STORAGE_BUCKET", "").strip(),
        "messagingSenderId": os.environ.get("FIREBASE_MESSAGING_SENDER_ID", "").strip(),
        "appId": os.environ.get("FIREBASE_APP_ID", "").strip(),
    }


def is_firebase_web_ready():
    cfg = get_firebase_web_config()
    return bool(cfg["apiKey"] and cfg["authDomain"] and cfg["projectId"] and cfg["appId"])


# -------------------------------------------------------
# Authentication, Cart & Validation Helpers
# -------------------------------------------------------

def get_current_user():
    user_session = session.get("user")
    if not user_session or not user_session.get("user_id"):
        return None
    user = repo_get_user_by_id(user_session["user_id"])
    if not user:
        session.pop("user", None)
        return None
    return user


def start_user_session(user):
    session["user"] = {
        "user_id": user["user_id"],
        "name": user["name"],
        "email": user.get("email", ""),
        "phone": user.get("phone", ""),
        "auth_type": user["auth_type"],
    }


def is_safe_redirect(target):
    if not target:
        return False
    parsed = urlparse(target)
    return not parsed.scheme and not parsed.netloc and target.startswith("/")


def login_required(view_func):
    @wraps(view_func)
    def wrapped(*args, **kwargs):
        if not get_current_user():
            if request.path.startswith("/api/"):
                return jsonify({"success": False, "error": "Authentication required. Please login."}), 401
            next_path = request.full_path.rstrip("?")
            flash("Please login with your email and password to continue.", "info")
            return redirect(url_for("login", next=next_path))
        return view_func(*args, **kwargs)

    return wrapped


def normalize_buy_now_item():
    """Return the validated Buy Now item from session (separate from shopping cart)."""
    entry = session.get("buy_now_item")
    if not entry or not entry.get("product_id"):
        return None
    product = repo_get_product(entry["product_id"])
    if not product:
        session.pop("buy_now_item", None)
        return None
    qty = max(1, min(10, int(entry.get("quantity", 1))))
    images = product.get("images") or [product.get("image", "")]
    return {
        "product_id": product["product_id"],
        "name": product["name"],
        "price": int(product["price"]),
        "image": images[0] if images else "",
        "quantity": qty,
    }


def get_cart_count():
    return sum(int(item.get("quantity", 1)) for item in session.get("cart", []))


def normalize_cart_items():
    """Rebuild cart items with server-verified prices (prevents tampering & cookie bloat)."""
    raw_cart = session.get("cart", [])
    products_map = repo_get_products_map()
    name_to_id = {p["name"]: pid for pid, p in products_map.items()}

    items = []
    for entry in raw_cart:
        pid = entry.get("product_id") or name_to_id.get(entry.get("name"))
        if pid and pid in products_map:
            product = products_map[pid]
            qty = max(1, min(20, int(entry.get("quantity", 1))))
            images = product.get("images") or [product.get("image", "")]
            items.append(
                {
                    "product_id": pid,
                    "name": product["name"],
                    "price": int(product["price"]),
                    "image": images[0] if images else "",
                    "quantity": qty,
                }
            )
    return items


def extract_ten_digit_phone(phone_str):
    if not phone_str:
        return ""
    digits = re.sub(r"\D", "", phone_str)
    return digits[-10:] if len(digits) >= 10 else digits


def validate_address_form(form):
    data = {
        "full_name": (form.get("full_name") or "").strip(),
        "phone": re.sub(r"\D", "", form.get("phone") or ""),
        "street": (form.get("street") or "").strip(),
        "landmark": (form.get("landmark") or "").strip(),
        "city": (form.get("city") or "").strip(),
        "state": (form.get("state") or "").strip(),
        "pincode": re.sub(r"\D", "", form.get("pincode") or ""),
    }

    errors = []
    if len(data["full_name"]) < 2:
        errors.append("Please enter a valid full name.")
    if len(data["phone"]) != 10:
        errors.append("Please enter a valid 10-digit mobile number.")
    if len(data["street"]) < 5:
        errors.append("Please enter your full street address / house number.")
    if len(data["city"]) < 2:
        errors.append("Please enter your city.")
    if len(data["state"]) < 2:
        errors.append("Please enter your state.")
    if len(data["pincode"]) != 6:
        errors.append("Please enter a valid 6-digit PIN code.")

    return data, errors


def validate_product_payload(payload, partial=False):
    errors = []
    cleaned = {}

    if not partial or "name" in payload:
        name = (payload.get("name") or "").strip()
        if len(name) < 2:
            errors.append("Product name must be at least 2 characters.")
        else:
            cleaned["name"] = name

    if not partial or "price" in payload:
        try:
            price = int(payload.get("price"))
            if price <= 0:
                raise ValueError()
            cleaned["price"] = price
        except (TypeError, ValueError):
            errors.append("Price must be a positive integer.")

    if not partial or "category" in payload:
        category = (payload.get("category") or "Furniture").strip()
        cleaned["category"] = category or "Furniture"

    for field in ("description", "material", "dimensions"):
        if field in payload or not partial:
            cleaned[field] = (payload.get(field) or "").strip()

    if "stock" in payload or not partial:
        try:
            cleaned["stock"] = max(0, int(payload.get("stock", 10)))
        except (TypeError, ValueError):
            errors.append("Stock must be a non-negative integer.")

    if "images" in payload or "image" in payload or not partial:
        raw_images = payload.get("images")
        if isinstance(raw_images, list):
            imgs = [str(u).strip() for u in raw_images if str(u).strip()]
        elif payload.get("image"):
            imgs = [str(payload.get("image")).strip()]
        else:
            imgs = []
        if imgs:
            cleaned["images"] = imgs
            cleaned["image"] = imgs[0]
        elif not partial:
            cleaned["images"] = [DEFAULT_PRODUCTS["chair"]["images"][0]]
            cleaned["image"] = cleaned["images"][0]

    return cleaned, errors


@app.context_processor
def inject_globals():
    mode, mode_reason = get_runtime_mode()
    return {
        "current_user": get_current_user(),
        "cart_count": get_cart_count(),
        "app_mode": mode,
        "app_mode_reason": mode_reason,
        "aws_region": AWS_REGION,
        "sns_configured": bool(SNS_TOPIC_ARN),
        "s3_configured": bool(S3_BUCKET_NAME),
        "s3_bucket_name": S3_BUCKET_NAME,
        "otp_verified": bool(session.get("otp_verified")),
        "verified_phone": session.get("verified_phone", ""),
    }


# -------------------------------------------------------
# HTML Page Routes (2-Step Auth: Real Mobile OTP -> Email/Password)
# -------------------------------------------------------

@app.route("/")
def home():
    if get_current_user():
        return redirect(url_for("index"))
    next_url = request.args.get("next", "")
    return redirect(url_for("login", next=next_url) if next_url else url_for("login"))


def _handle_email_login(template_name):
    """Standard Email & Password login handler."""
    next_url = request.values.get("next", "")

    if request.method == "POST":
        email = (request.form.get("email") or "").strip().lower()
        password = request.form.get("password") or ""

        if not email or not password:
            flash("Please enter email and password.", "error")
            return render_template(template_name, next_url=next_url), 400

        user = repo_get_user_by_email(email)
        if not user or not user.get("password_hash") or not check_password_hash(user["password_hash"], password):
            flash("Invalid email or password. New here? Please create an account below.", "error")
            return render_template(template_name, next_url=next_url), 401

        start_user_session(user)
        flash(f"Welcome back, {user['name']}!", "success")

        if is_safe_redirect(next_url):
            return redirect(next_url)
        return redirect(url_for("index"))

    return render_template(template_name, next_url=next_url)


@app.route("/email-login", methods=["GET", "POST"])
def email_login():
    return _handle_email_login("email_login.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    return _handle_email_login("login.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    next_url = request.values.get("next", "")

    if request.method == "POST":
        name = (request.form.get("username") or "").strip()
        email = (request.form.get("email") or "").strip().lower()
        password = request.form.get("password") or ""

        if not name or not email or not password:
            flash("Please fill in all fields.", "error")
            return render_template("register.html", next_url=next_url), 400

        if len(password) < 6:
            flash("Password must be at least 6 characters long.", "error")
            return render_template("register.html", next_url=next_url), 400

        user = repo_create_email_user(name, email, generate_password_hash(password))
        if not user:
            flash("An account with this email already exists. Please login.", "error")
            return render_template("register.html", next_url=next_url), 409

        start_user_session(user)
        send_sns_notification(
            user_id=user["user_id"],
            event_type="CUSTOMER_REGISTERED",
            subject="Welcome to FurnishFusion!",
            message=f"Hello {user['name']}, your FurnishFusion account ({user['email']}) is ready.",
            metadata={"email": user["email"]},
        )
        flash("Registration successful! Welcome to FurnishFusion.", "success")
        if is_safe_redirect(next_url):
            return redirect(next_url)
        return redirect(url_for("index"))

    return render_template("register.html", next_url=next_url)


@app.route("/logout")
def logout():
    session.pop("user", None)
    session.pop("otp_verified", None)
    session.pop("verified_phone", None)
    session.pop("verified_firebase_uid", None)
    session.pop("buy_now_item", None)
    flash("You have been logged out.", "info")
    return redirect(url_for("login"))


@app.route("/mobile_login")
def mobile_login():
    next_url = request.args.get("next", "")
    return redirect(url_for("login", next=next_url) if next_url else url_for("login"))


@app.route("/send-otp", methods=["POST"])
def send_otp_redirect():
    return redirect(url_for("login"))


@app.route("/auth/firebase-verify", methods=["POST"])
def firebase_verify():
    """
    Step 1 of 2: Verify real Firebase ID token via firebase-admin after SMS OTP.
    Sets session['otp_verified'] and redirects to Step 2 (/email-login) for email & password.
    """
    payload = request.get_json(silent=True) or {}
    id_token = (payload.get("idToken") or "").strip()
    next_url = (payload.get("next") or "").strip()

    if not id_token:
        return jsonify({"success": False, "error": "Missing Firebase ID token."}), 400

    if not init_firebase_admin():
        return (
            jsonify(
                {
                    "success": False,
                    "error": (
                        "Firebase Admin SDK is not configured on the server yet. "
                        "Place serviceAccountKey.json in the project folder and restart Flask."
                    ),
                }
            ),
            503,
        )

    try:
        decoded_token = firebase_auth_module.verify_id_token(id_token)
        firebase_uid = decoded_token.get("uid")
        phone = decoded_token.get("phone_number")

        if not firebase_uid or not phone:
            return jsonify({"success": False, "error": "Token missing verified phone number."}), 400

        # Ensure phone identity exists in database, then proceed to Step 2 (Email & Password)
        repo_get_or_create_phone_user(firebase_uid, phone)
        session["otp_verified"] = True
        session["verified_phone"] = phone
        session["verified_firebase_uid"] = firebase_uid

        redirect_target = (
            url_for("email_login", next=next_url) if is_safe_redirect(next_url) else url_for("email_login")
        )
        return jsonify(
            {
                "success": True,
                "phone": phone,
                "otp_verified": True,
                "redirect_url": redirect_target,
            }
        )
    except Exception:
        return jsonify({"success": False, "error": "Invalid or expired Firebase token."}), 401


@app.route("/index")
def index():
    category = request.args.get("category", "")
    search_query = request.args.get("q", "").strip()
    product_list = repo_list_products(category=category or None, search_query=search_query or None)
    all_products = repo_list_products()
    categories = sorted({p.get("category", "Furniture") for p in all_products})
    products_map = {p["product_id"]: p for p in product_list}
    return render_template(
        "index.html",
        products=products_map,
        categories=categories,
        selected_category=category or "All",
        search_query=search_query,
    )


@app.route("/product/<product_id>")
def product_details(product_id):
    product = repo_get_product(product_id)
    if not product:
        flash("Product not found.", "error")
        return redirect(url_for("index"))

    all_products = repo_get_products_map()
    related = {pid: pdata for pid, pdata in all_products.items() if pid != product_id}
    # Keep related section concise (up to 3 items)
    related = dict(list(related.items())[:3])

    return render_template(
        "product_details.html",
        product=product,
        product_id=product_id,
        related_products=related,
    )


@app.route("/add_to_cart", methods=["POST"])
def add_to_cart():
    product_id = request.form.get("product_id")
    next_url = request.form.get("next", "")

    try:
        qty_to_add = max(1, min(10, int(request.form.get("quantity", 1))))
    except ValueError:
        qty_to_add = 1

    product = repo_get_product(product_id) if product_id else None
    if product:
        cart_items = normalize_cart_items()
        found = False
        for item in cart_items:
            if item["product_id"] == product_id:
                item["quantity"] = min(20, item["quantity"] + qty_to_add)
                found = True
                break

        if not found:
            images = product.get("images") or [product.get("image", "")]
            cart_items.append(
                {
                    "product_id": product_id,
                    "name": product["name"],
                    "price": int(product["price"]),
                    "image": images[0] if images else "",
                    "quantity": qty_to_add,
                }
            )

        session["cart"] = cart_items
        flash(f"Added {product['name']} to your cart!", "success")

    if is_safe_redirect(next_url):
        return redirect(next_url)
    return redirect(url_for("index"))


@app.route("/update_quantity", methods=["POST"])
def update_quantity():
    product_id = request.form.get("product_id")
    name = request.form.get("name")
    action = request.form.get("action")

    cart_items = normalize_cart_items()
    for item in cart_items:
        matches = (product_id and item["product_id"] == product_id) or (name and item["name"] == name)
        if matches:
            if action == "increase":
                item["quantity"] = min(20, item["quantity"] + 1)
            elif action == "decrease":
                item["quantity"] -= 1

            if item["quantity"] <= 0:
                cart_items.remove(item)
            break

    session["cart"] = cart_items
    return redirect(url_for("cart"))


@app.route("/remove_from_cart", methods=["POST"])
def remove_from_cart():
    product_id = request.form.get("product_id")
    name = request.form.get("name")
    cart_items = normalize_cart_items()
    session["cart"] = [
        item
        for item in cart_items
        if not ((product_id and item["product_id"] == product_id) or (name and item["name"] == name))
    ]
    return redirect(url_for("cart"))


@app.route("/cart")
def cart():
    cart_items = normalize_cart_items()
    total = sum(item["price"] * item["quantity"] for item in cart_items)
    return render_template("cart.html", cart_items=cart_items, total=total)


@app.route("/address", methods=["GET", "POST"])
@login_required
def address():
    user = get_current_user()
    next_url = request.values.get("next", "")
    default_phone = extract_ten_digit_phone(session.get("verified_phone") or user.get("phone"))

    if request.method == "POST":
        address_data, errors = validate_address_form(request.form)
        if errors:
            for err in errors:
                flash(err, "error")
            return render_template(
                "address.html",
                saved_address=address_data,
                default_phone=default_phone,
                next_url=next_url,
            ), 400

        repo_save_address(user["user_id"], address_data)
        flash("Delivery address saved successfully!", "success")
        if is_safe_redirect(next_url):
            return redirect(next_url)
        return redirect(url_for("address"))

    saved_address = repo_get_address(user["user_id"])
    return render_template(
        "address.html",
        saved_address=saved_address,
        default_phone=default_phone,
        next_url=next_url,
    )


@app.route("/buy_now", methods=["POST"])
def buy_now():
    """Store a single item for express checkout without modifying the customer's regular cart."""
    product_id = (request.form.get("product_id") or "").strip()
    try:
        qty = max(1, min(10, int(request.form.get("quantity", 1))))
    except ValueError:
        qty = 1

    product = repo_get_product(product_id) if product_id else None
    if not product:
        flash("Product not found.", "error")
        return redirect(url_for("index"))

    images = product.get("images") or [product.get("image", "")]
    session["buy_now_item"] = {
        "product_id": product_id,
        "name": product["name"],
        "price": int(product["price"]),
        "image": images[0] if images else "",
        "quantity": qty,
    }
    return redirect(url_for("checkout", mode="buy_now"))


@app.route("/checkout")
@login_required
def checkout():
    checkout_mode = "buy_now" if request.args.get("mode") == "buy_now" else "cart"
    if checkout_mode == "buy_now":
        buy_item = normalize_buy_now_item()
        if not buy_item:
            flash("Please choose a product to buy now.", "info")
            return redirect(url_for("index"))
        checkout_items = [buy_item]
    else:
        checkout_items = normalize_cart_items()
        if not checkout_items:
            flash("Your cart is empty. Add furniture before checking out.", "info")
            return redirect(url_for("cart"))

    user = get_current_user()
    saved_address = repo_get_address(user["user_id"])
    total = sum(item["price"] * item["quantity"] for item in checkout_items)
    default_phone = extract_ten_digit_phone(session.get("verified_phone") or user.get("phone"))

    return render_template(
        "checkout.html",
        cart_items=checkout_items,
        total=total,
        saved_address=saved_address,
        default_phone=default_phone,
        checkout_mode=checkout_mode,
    )


@app.route("/place_order", methods=["POST"])
@login_required
def place_order():
    checkout_mode = "buy_now" if request.form.get("checkout_mode") == "buy_now" else "cart"
    if checkout_mode == "buy_now":
        buy_item = normalize_buy_now_item()
        if not buy_item:
            flash("Your Buy Now session expired. Please try again.", "info")
            return redirect(url_for("index"))
        order_cart_items = [buy_item]
    else:
        order_cart_items = normalize_cart_items()
        if not order_cart_items:
            flash("Your cart is empty.", "info")
            return redirect(url_for("cart"))

    user = get_current_user()
    address_data, errors = validate_address_form(request.form)
    payment_method = (request.form.get("payment_method") or "Cash on Delivery").strip()
    if payment_method not in ALLOWED_PAYMENT_METHODS:
        payment_method = "Cash on Delivery"

    if errors:
        for err in errors:
            flash(err, "error")
        total = sum(item["price"] * item["quantity"] for item in order_cart_items)
        default_phone = extract_ten_digit_phone(session.get("verified_phone") or user.get("phone"))
        return render_template(
            "checkout.html",
            cart_items=order_cart_items,
            total=total,
            saved_address=address_data,
            default_phone=default_phone,
            checkout_mode=checkout_mode,
        ), 400

    repo_save_address(user["user_id"], address_data)
    total = sum(item["price"] * item["quantity"] for item in order_cart_items)

    order = repo_create_order(
        user_id=user["user_id"],
        customer_email=user.get("email", ""),
        address_data=address_data,
        payment_method=payment_method,
        cart_items=order_cart_items,
        total_amount=total,
    )

    notification = send_sns_notification(
        user_id=user["user_id"],
        event_type="ORDER_PLACED",
        subject=f"FurnishFusion Order Confirmed: {order['order_id']}",
        message=(
            f"Hi {order['customer_name']}, your order {order['order_id']} for "
            f"Rs.{order['total_amount']:,} has been confirmed and will ship to "
            f"{order['city']}, {order['state']} - {order['pincode']}."
        ),
        metadata={"order_id": order["order_id"], "total_amount": order["total_amount"], "checkout_mode": checkout_mode},
    )

    # Clear ONLY the purchased flow so Buy Now never erases the regular cart
    if checkout_mode == "buy_now":
        session.pop("buy_now_item", None)
    else:
        session["cart"] = []

    status_label = "sent via Amazon SNS" if notification["delivery_status"] == "published_to_sns" else "logged (SNS simulated locally)"
    flash(f"Order {order['order_id']} placed! Notification {status_label}.", "success")
    return redirect(url_for("order_confirmation", order_id=order["order_id"]))


@app.route("/order-confirmation/<order_id>")
@login_required
def order_confirmation(order_id):
    user = get_current_user()
    order = repo_get_order(order_id, user["user_id"])
    if not order:
        flash("Order not found.", "error")
        return redirect(url_for("my_orders"))
    return render_template("order_confirmation.html", order=order)


@app.route("/my-orders")
@login_required
def my_orders():
    user = get_current_user()
    orders = repo_list_orders_by_user(user["user_id"])
    notifications = repo_list_notifications(user["user_id"])
    return render_template(
        "my_orders.html",
        orders=orders,
        notifications=notifications,
        allowed_statuses=ALLOWED_ORDER_STATUSES,
    )


# -------------------------------------------------------
# REST API Endpoints (JSON + Full CRUD + AWS Status)
# -------------------------------------------------------

@app.route("/api/health", methods=["GET"])
@app.route("/api/status", methods=["GET"])
def api_status():
    mode, reason = get_runtime_mode()
    return jsonify(
        {
            "success": True,
            "service": "FurnishFusion",
            "mode": mode,
            "reason": reason,
            "product_count": len(repo_list_products()),
            "aws": {
                "boto3_installed": BOTO3_AVAILABLE,
                "region": AWS_REGION,
                "dynamodb_tables": TABLE_NAMES,
                "sns_topic_configured": bool(SNS_TOPIC_ARN),
                "s3_bucket_configured": bool(S3_BUCKET_NAME),
                "s3_bucket_name": S3_BUCKET_NAME,
                "s3_images_prefix": S3_IMAGES_PREFIX,
                "s3_use_presigned_urls": S3_USE_PRESIGNED_URLS,
                "auth_method": "IAM Instance Profile / Boto3 Default Credential Chain",
            },
            "storage": "Amazon DynamoDB" if mode == "aws" else "Local Demo JSON (instance/demo_data.json)",
            "images_storage": (
                f"Amazon S3 ({S3_BUCKET_NAME})"
                if (mode == "aws" and S3_BUCKET_NAME)
                else "Verified Unique Unsplash URLs / Local static/images/products/"
            ),
            "notifications": "Amazon SNS" if (mode == "aws" and SNS_TOPIC_ARN) else "Simulated Local SNS Log",
            "auth_flow": "Email & Password Login",
            "timestamp": now_timestamp(),
        }
    )


@app.route("/api/products/<product_id>/image", methods=["POST"])
@login_required
def api_upload_product_image(product_id):
    """Upload a product image to AWS S3 (AWS mode) or static/images/products/ (Local mode)."""
    existing = repo_get_product(product_id)
    if not existing:
        return jsonify({"success": False, "error": "Product not found."}), 404

    upload = request.files.get("image")
    if not upload or not upload.filename:
        return jsonify({"success": False, "error": "No image file provided."}), 400

    ext = upload.filename.rsplit(".", 1)[-1].lower() if "." in upload.filename else ""
    if ext not in ALLOWED_IMAGE_EXTENSIONS:
        return jsonify({"success": False, "error": "Allowed formats: jpg, jpeg, png, webp."}), 400

    file_bytes = upload.read(5 * 1024 * 1024 + 1)
    if len(file_bytes) > 5 * 1024 * 1024:
        return jsonify({"success": False, "error": "Image size must be 5 MB or less."}), 400

    mime_map = {"jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png", "webp": "image/webp"}
    result = upload_product_image(file_bytes, product_id, ext, mime_map[ext])

    if result["s3_key"]:
        existing["s3_key"] = result["s3_key"]
    else:
        existing["image"] = result["local_url"]
        existing["images"] = [result["local_url"]] + [u for u in existing.get("images", []) if u != result["local_url"]]

    saved = repo_save_product(existing)
    return jsonify({"success": True, "upload": result, "product": apply_resolved_images(saved)})


# --- Products REST CRUD ---

@app.route("/api/products", methods=["GET"])
def api_list_products():
    category = request.args.get("category")
    search_query = request.args.get("q")
    items = repo_list_products(category=category, search_query=search_query)
    return jsonify({"success": True, "count": len(items), "products": items})


@app.route("/api/products/<product_id>", methods=["GET"])
def api_get_product(product_id):
    product = repo_get_product(product_id)
    if not product:
        return jsonify({"success": False, "error": "Product not found."}), 404
    return jsonify({"success": True, "product": product})


@app.route("/api/products", methods=["POST"])
@login_required
def api_create_product():
    payload = request.get_json(silent=True) or {}
    cleaned, errors = validate_product_payload(payload, partial=False)
    if errors:
        return jsonify({"success": False, "errors": errors}), 400

    raw_pid = (payload.get("product_id") or cleaned["name"]).lower()
    slug = re.sub(r"[^a-z0-9]+", "-", raw_pid).strip("-") or generate_id("prod", 6).lower()
    if repo_get_product(slug):
        return jsonify({"success": False, "error": f"Product ID '{slug}' already exists."}), 409

    cleaned["product_id"] = slug
    saved = repo_save_product(cleaned)
    return jsonify({"success": True, "product": saved}), 201


@app.route("/api/products/<product_id>", methods=["PUT", "PATCH"])
@login_required
def api_update_product(product_id):
    existing = repo_get_product(product_id)
    if not existing:
        return jsonify({"success": False, "error": "Product not found."}), 404

    payload = request.get_json(silent=True) or {}
    cleaned, errors = validate_product_payload(payload, partial=True)
    if errors:
        return jsonify({"success": False, "errors": errors}), 400

    existing.update(cleaned)
    existing["product_id"] = product_id
    saved = repo_save_product(existing)
    return jsonify({"success": True, "product": saved})


@app.route("/api/products/<product_id>", methods=["DELETE"])
@login_required
def api_delete_product(product_id):
    deleted = repo_delete_product(product_id)
    if not deleted:
        return jsonify({"success": False, "error": "Product not found."}), 404
    return jsonify({"success": True, "deleted_product_id": product_id})


# --- Cart REST CRUD ---

@app.route("/api/cart", methods=["GET"])
def api_get_cart():
    items = normalize_cart_items()
    total = sum(i["price"] * i["quantity"] for i in items)
    return jsonify({"success": True, "items": items, "count": get_cart_count(), "total": total})


@app.route("/api/cart", methods=["POST"])
def api_add_cart():
    payload = request.get_json(silent=True) or {}
    product_id = (payload.get("product_id") or "").strip()
    try:
        qty = max(1, min(10, int(payload.get("quantity", 1))))
    except (TypeError, ValueError):
        return jsonify({"success": False, "error": "Quantity must be an integer between 1 and 10."}), 400

    product = repo_get_product(product_id)
    if not product:
        return jsonify({"success": False, "error": "Product not found."}), 404

    cart_items = normalize_cart_items()
    for item in cart_items:
        if item["product_id"] == product_id:
            item["quantity"] = min(20, item["quantity"] + qty)
            break
    else:
        images = product.get("images") or [product.get("image", "")]
        cart_items.append(
            {
                "product_id": product_id,
                "name": product["name"],
                "price": int(product["price"]),
                "image": images[0] if images else "",
                "quantity": qty,
            }
        )

    session["cart"] = cart_items
    total = sum(i["price"] * i["quantity"] for i in cart_items)
    return jsonify({"success": True, "items": cart_items, "count": get_cart_count(), "total": total})


@app.route("/api/cart/<product_id>", methods=["PATCH"])
def api_update_cart(product_id):
    payload = request.get_json(silent=True) or {}
    try:
        qty = int(payload.get("quantity", 1))
    except (TypeError, ValueError):
        return jsonify({"success": False, "error": "Quantity must be an integer."}), 400

    cart_items = normalize_cart_items()
    updated = False
    for item in cart_items:
        if item["product_id"] == product_id:
            updated = True
            if qty <= 0:
                cart_items.remove(item)
            else:
                item["quantity"] = min(20, qty)
            break

    if not updated:
        return jsonify({"success": False, "error": "Item not in cart."}), 404

    session["cart"] = cart_items
    total = sum(i["price"] * i["quantity"] for i in cart_items)
    return jsonify({"success": True, "items": cart_items, "count": get_cart_count(), "total": total})


@app.route("/api/cart/<product_id>", methods=["DELETE"])
def api_remove_cart(product_id):
    cart_items = normalize_cart_items()
    new_items = [i for i in cart_items if i["product_id"] != product_id]
    if len(new_items) == len(cart_items):
        return jsonify({"success": False, "error": "Item not in cart."}), 404
    session["cart"] = new_items
    total = sum(i["price"] * i["quantity"] for i in new_items)
    return jsonify({"success": True, "items": new_items, "count": get_cart_count(), "total": total})


# --- Address REST CRUD ---

@app.route("/api/address", methods=["GET"])
@login_required
def api_get_address():
    user = get_current_user()
    addr = repo_get_address(user["user_id"])
    return jsonify({"success": True, "address": addr})


@app.route("/api/address", methods=["PUT", "POST"])
@login_required
def api_save_address():
    user = get_current_user()
    payload = request.get_json(silent=True) or {}
    address_data, errors = validate_address_form(payload)
    if errors:
        return jsonify({"success": False, "errors": errors}), 400
    saved = repo_save_address(user["user_id"], address_data)
    return jsonify({"success": True, "address": saved})


# --- Orders REST CRUD + SNS Notifications ---

@app.route("/api/orders", methods=["GET"])
@login_required
def api_list_orders():
    user = get_current_user()
    orders = repo_list_orders_by_user(user["user_id"])
    return jsonify({"success": True, "count": len(orders), "orders": orders})


@app.route("/api/orders/<order_id>", methods=["GET"])
@login_required
def api_get_order(order_id):
    user = get_current_user()
    order = repo_get_order(order_id, user["user_id"])
    if not order:
        return jsonify({"success": False, "error": "Order not found."}), 404
    return jsonify({"success": True, "order": order})


@app.route("/api/orders", methods=["POST"])
@login_required
def api_create_order():
    user = get_current_user()
    cart_items = normalize_cart_items()
    if not cart_items:
        return jsonify({"success": False, "error": "Your cart is empty."}), 400

    payload = request.get_json(silent=True) or {}
    address_source = payload if payload.get("full_name") else (repo_get_address(user["user_id"]) or {})
    address_data, errors = validate_address_form(address_source)
    if errors:
        return jsonify({"success": False, "errors": errors}), 400

    payment_method = (payload.get("payment_method") or "Cash on Delivery").strip()
    if payment_method not in ALLOWED_PAYMENT_METHODS:
        payment_method = "Cash on Delivery"

    repo_save_address(user["user_id"], address_data)
    total = sum(i["price"] * i["quantity"] for i in cart_items)
    order = repo_create_order(
        user_id=user["user_id"],
        customer_email=user.get("email", ""),
        address_data=address_data,
        payment_method=payment_method,
        cart_items=cart_items,
        total_amount=total,
    )

    notification = send_sns_notification(
        user_id=user["user_id"],
        event_type="ORDER_PLACED",
        subject=f"FurnishFusion Order Confirmed: {order['order_id']}",
        message=(
            f"Hi {order['customer_name']}, your order {order['order_id']} for "
            f"Rs.{order['total_amount']:,} has been confirmed."
        ),
        metadata={"order_id": order["order_id"], "total_amount": order["total_amount"]},
    )

    session["cart"] = []
    return jsonify({"success": True, "order": order, "notification": notification}), 201


@app.route("/api/orders/<order_id>/status", methods=["PATCH"])
@login_required
def api_update_order_status(order_id):
    user = get_current_user()
    payload = request.get_json(silent=True) or {}
    new_status = (payload.get("status") or "").strip()

    if new_status not in ALLOWED_ORDER_STATUSES:
        return (
            jsonify(
                {
                    "success": False,
                    "error": f"Invalid status. Allowed values: {', '.join(ALLOWED_ORDER_STATUSES)}",
                }
            ),
            400,
        )

    order = repo_update_order_status(order_id, user["user_id"], new_status)
    if not order:
        return jsonify({"success": False, "error": "Order not found."}), 404

    notification = send_sns_notification(
        user_id=user["user_id"],
        event_type="ORDER_STATUS_UPDATED",
        subject=f"FurnishFusion Order {order_id}: {new_status}",
        message=f"Update: Your FurnishFusion order {order_id} status is now '{new_status}'.",
        metadata={"order_id": order_id, "status": new_status},
    )

    return jsonify({"success": True, "order": order, "notification": notification})


@app.route("/api/orders/<order_id>", methods=["DELETE"])
@login_required
def api_delete_order(order_id):
    user = get_current_user()
    deleted = repo_delete_order(order_id, user["user_id"])
    if not deleted:
        return jsonify({"success": False, "error": "Order not found."}), 404

    notification = send_sns_notification(
        user_id=user["user_id"],
        event_type="ORDER_REMOVED",
        subject=f"FurnishFusion Order {order_id} Cancelled",
        message=f"Your FurnishFusion order {order_id} has been cancelled and removed.",
        metadata={"order_id": order_id},
    )
    return jsonify({"success": True, "deleted_order_id": order_id, "notification": notification})


@app.route("/api/notifications", methods=["GET"])
@login_required
def api_list_notifications():
    user = get_current_user()
    items = repo_list_notifications(user["user_id"])
    return jsonify({"success": True, "count": len(items), "notifications": items})


# -------------------------------------------------------
# Error Handlers
# -------------------------------------------------------

@app.errorhandler(404)
def handle_404(_error):
    if request.path.startswith("/api/"):
        return jsonify({"success": False, "error": "API endpoint not found."}), 404
    flash("The requested page was not found.", "error")
    return redirect(url_for("index"))


@app.errorhandler(500)
def handle_500(error):
    logger.error("Server error: %s", error)
    if request.path.startswith("/api/"):
        return jsonify({"success": False, "error": "Internal server error."}), 500
    flash("Something went wrong. Please try again.", "error")
    return redirect(url_for("index"))


def _auto_seed_aws_products_if_empty():
    """On AWS startup, auto-seed FurnishFusionProducts only if the table is completely empty."""
    try:
        table = get_dynamo_table("products")
        count_resp = table.scan(Select="COUNT", Limit=1)
        if count_resp.get("Count", 0) == 0:
            logger.info("DynamoDB '%s' is empty — auto-seeding %d products...", TABLE_NAMES["products"], len(DEFAULT_PRODUCTS))
            with table.batch_writer() as batch:
                for product in DEFAULT_PRODUCTS.values():
                    record = dict(product)
                    record["updated_at"] = now_timestamp()
                    record.setdefault("created_at", now_timestamp())
                    batch.put_item(Item=to_dynamodb_value(record))
            logger.info("Auto-seeded %d products into DynamoDB.", len(DEFAULT_PRODUCTS))
    except Exception as exc:
        logger.warning("Skipped DynamoDB auto-seed check (%s). You can run 'python app.py --seed-aws' manually.", type(exc).__name__)


# Initialize storage on startup
if is_aws_mode():
    _auto_seed_aws_products_if_empty()
else:
    _ensure_demo_file()


def seed_products_to_dynamodb():
    """Safely upsert all 50 DEFAULT_PRODUCTS into Amazon DynamoDB without touching orders/users."""
    ok, reason = _init_aws_clients()
    if not ok:
        raise RuntimeError(f"Cannot connect to DynamoDB: {reason}")
    table = _dynamodb_resource.Table(TABLE_NAMES["products"])
    with table.batch_writer() as batch:
        for product in DEFAULT_PRODUCTS.values():
            record = dict(product)
            record["updated_at"] = now_timestamp()
            record.setdefault("created_at", now_timestamp())
            batch.put_item(Item=to_dynamodb_value(record))
    print(f"Seeded {len(DEFAULT_PRODUCTS)} products into DynamoDB table '{TABLE_NAMES['products']}'.")


def sync_product_images_to_s3():
    """Download the 50 unique product images and upload them to Amazon S3 + update s3_key."""
    import urllib.request

    if not S3_BUCKET_NAME:
        raise RuntimeError("S3_BUCKET_NAME is not set in environment / .env.")
    ok, reason = _init_aws_clients()
    if not ok:
        raise RuntimeError(f"Cannot initialize AWS clients: {reason}")

    table = _dynamodb_resource.Table(TABLE_NAMES["products"])
    uploaded = 0
    for pid, product in DEFAULT_PRODUCTS.items():
        source_url = product["images"][0]
        req = urllib.request.Request(source_url, headers={"User-Agent": "FurnishFusion-S3-Sync/1.0"})
        with urllib.request.urlopen(req, timeout=20) as resp:
            img_bytes = resp.read()
        key = f"{S3_IMAGES_PREFIX}{pid}.jpg"
        _s3_client.put_object(
            Bucket=S3_BUCKET_NAME,
            Key=key,
            Body=img_bytes,
            ContentType="image/jpeg",
        )
        table.update_item(
            Key={"product_id": pid},
            UpdateExpression="SET s3_key = :k, updated_at = :u",
            ExpressionAttributeValues={":k": key, ":u": now_timestamp()},
        )
        uploaded += 1
        print(f"[{uploaded}/{len(DEFAULT_PRODUCTS)}] Uploaded s3://{S3_BUCKET_NAME}/{key}")


if __name__ == "__main__":
    import sys

    if "--seed-aws" in sys.argv:
        seed_products_to_dynamodb()
    elif "--upload-s3-images" in sys.argv:
        sync_product_images_to_s3()
    else:
        host = os.environ.get("FLASK_HOST", "127.0.0.1")
        port = int(os.environ.get("FLASK_PORT", "5000"))
        mode, reason = get_runtime_mode()
        logger.info("Starting FurnishFusion on http://%s:%s | mode=%s (%s)", host, port, mode, reason)
        app.run(host=host, port=port, debug=os.environ.get("FLASK_DEBUG", "true").lower() == "true")
