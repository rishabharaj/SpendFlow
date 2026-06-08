from __future__ import annotations

import json
import logging
import os
import random
from pathlib import Path
from typing import Any

import joblib
import mlflow
import mlflow.sklearn
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, classification_report, f1_score
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline

from spendflow.config import get_settings
from spendflow.ml.categorizer import reload_categorizer_cache

logger = logging.getLogger(__name__)

# Diverse, realistic Indian GST & international vendor + line-item templates per category.
# Each entry uses distinct vendors, items, HSN/SAC descriptions, and phrasing so train/val splits
# evaluate genuine generalization across unseen merchant & item combinations.
SYNTHETIC_BANK: dict[str, list[tuple[str, list[str], str]]] = {
    "Meals": [
        ("Third Wave Coffee Roasters", ["Cappuccino Regular", "Artisan Croissant", "Cold Brew Bottle"], "HSN 2101 Cafe Dining"),
        ("Blue Tokai Coffee", ["Pour Over Arabica", "Avocado Toast", "Filter Coffee Pack"], "SAC 996331 Restaurant Service"),
        ("Biryani Blues Pvt Ltd", ["Hyderabadi Veg Biryani", "Paneer Tikka", "Raita Bowl"], "Tax Invoice Dine-in Catering"),
        ("Haldirams Foods International", ["Executive Thali Lunch", "Masala Dosa", "Sweet Lassi"], "GST 5% Restaurant Supply"),
        ("Social Kitchen & Bar", ["Team Working Lunch", "Grilled Sandwich", "Fresh Lime Soda"], "Hospitality Food Beverage"),
        ("Truffles Hospitality", ["All American Burger", "Pasta Alfredo", "Iced Tea"], "SAC 996332 Meal Bill"),
        ("MTR 1924 Foods", ["Rava Idli Breakfast", "Filter Kaapi", "Ghee Pongal"], "Food and Beverage Bill"),
        ("Chai Point Mountain Trail", ["Ginger Chai Flask", "Bun Maska", "Samosa Platter"], "Office Pantry Refreshments"),
        ("Barbeque Nation India", ["Corporate Team Dinner Buffet", "Mocktail Beverage"], "Team Outing Meal Receipt"),
        ("Pizza Bakery Bengaluru", ["Sourdough Margherita", "Garlic Bread", "Tiramisu"], "Client Lunch Receipt"),
        ("Saravana Bhavan Foods", ["South Indian Meals", "Mini Tiffin", "Badam Milk"], "Restaurant Cash Memo"),
        ("Subway India Franchise", ["Veggie Delite Sub", "Cookie Combo", "Mineral Water"], "Quick Service Lunch"),
        ("Nandos Casual Dining", ["Peri Peri Chicken Platter", "Spicy Rice", "Soft Drink"], "Business Dinner Invoice"),
        ("Toit Brewpub Kitchen", ["Wood Fired Pizza", "Nachos Supreme", "Sparkling Water"], "Dinner Hospitality"),
        ("FreshMenu Kitchens", ["Quinoa Power Bowl", "Teriyaki Rice Box"], "Working Lunch Delivery"),
        ("Bikanervala Sweets & Snacks", ["Assorted Snack Box", "Kaju Katli Gift Pack", "Chole Bhature"], "Team Celebration Snacks"),
        ("Corner House Ice Creams", ["Hot Chocolate Fudge", "Belgian Waffle"], "Dessert Cafe Receipt"),
        ("Empire Restaurant", ["Ghee Rice Combo", "Tandoori Roti", "Dal Tadka"], "Late Night Overtime Meal"),
        ("eatfit Nutrition", ["High Protein Thali", "Cold Pressed Juice"], "Lunch Meal Plan"),
        ("Starbucks Tata Alliance", ["Tall Latte", "Blueberry Muffin", "Espresso Shot"], "Client Coffee Meeting"),
        ("Theobroma Foods Pvt Ltd", ["Brownie Assortment Box", "Chicken Puff", "Cappuccino"], "Bakery Snacks Catering"),
        ("Dominos Pizza Jubilant", ["Farmhouse Medium Pizza", "Stuffed Garlic Bread"], "Sprint Review Lunch"),
        ("Sagar Ratna Restaurants", ["Executive Lunch Thali", "Sweet Lassi", "Raita"], "Travel Meal Receipt"),
        ("Smoke House Deli", ["Client Breakfast Meeting", "Eggs Benedict", "Fresh Orange Juice"], "Business Meal Invoice"),
    ],
    "Travel": [
        ("InterGlobe Aviation IndiGo", ["Flight DEL to BLR 6E-2145", "Seat Selection Fee"], "SAC 996425 Air Passenger Transport"),
        ("Vistara Tata SIA Airlines", ["Economy Flex Ticket BOM-DEL", "Baggage Allowance"], "PNR Domestic Airfare"),
        ("Uber India Systems Pvt Ltd", ["Airport Drop Kempegowda Terminal", "Toll Charges"], "Cab Ride Receipt SAC 996412"),
        ("ANI Technologies Ola Cabs", ["Prime Sedan Client Visit", "Surge & Parking"], "Local Taxi Invoice"),
        ("Taj Hotels IHCL", ["2 Nights Deluxe Room Stay", "Breakfast Included"], "SAC 996311 Hotel Accommodation"),
        ("Marriott Courtyard Pune", ["Business Travel Stay 1 Night", "Laundry Charge"], "Hotel Tax Invoice CGST SGST"),
        ("ITC Hotels Grand Chola", ["Executive Room Stay Chennai", "Airport Transfer"], "Corporate Lodging Bill"),
        ("Lemon Tree Hotels Ltd", ["Standard Room Booking Hyderabad", "Early Check-in"], "Hotel Accommodation Tariff"),
        ("IRCTC Indian Railways", ["Vande Bharat Executive Chair Car", "Catering Fee"], "Rail Ticket Reservation"),
        ("MakeMyTrip India Pvt Ltd", ["Round Trip Flight Booking", "Convenience Fee"], "Corporate Travel Booking"),
        ("Cleartrip Travel Services", ["Bengaluru to Mumbai Air Ticket", "Travel Insurance"], "E-Ticket Tax Invoice"),
        ("Savaari Car Rentals", ["Full Day Outstation Innova", "Driver Allowance", "State Toll"], "Car Hire Invoice"),
        ("IndianOil Highway Fuels", ["Diesel Fuel Receipt 45 Liters", "Fleet Card"], "Fuel Pump Receipt"),
        ("Bharat Petroleum Corp", ["Petrol XP95 Vehicle Refuel", "Motor Oil"], "Fuel Station Tax Invoice"),
        ("Zoomcar India Pvt Ltd", ["Self Drive Sedan 24 Hours", "Fastag Toll"], "Car Rental Invoice"),
        ("Ginger Hotels Roots Corp", ["Business Room Stay Gurugram", "Wi-Fi Tariff"], "Budget Hotel Tax Invoice"),
        ("Air India Express", ["Flight Kochi to Bengaluru", "Priority Check-in"], "Passenger Air Ticket"),
        ("BluSmart Electric Mobility", ["EV Cab Airport Pickup", "Zero Emission Ride"], "City Commute Receipt"),
        ("NHAI Fastag Toll Plaza", ["Electronic Toll Collection", "Highway Transit"], "Highway Toll Receipt"),
        ("Airport Authority Parking", ["Terminal 2 Multi Level Parking", "Vehicle Entry"], "Airport Parking Ticket"),
        ("Yatra Online Ltd", ["Corporate Hotel Voucher", "Service Charge"], "Travel Agency Invoice"),
        ("Radisson Blu Dwarka", ["Conference Stay 2 Nights", "Room Service"], "Accommodation Invoice"),
        ("Akasa Air SNV Aviation", ["Flight BLR to AMD", "Meal Onboard"], "Airline Tax Invoice"),
        ("RedBus India Pvt Ltd", ["AC Sleeper Intercity Bus Ticket", "Booking Fee"], "Bus Travel Receipt"),
    ],
    "Office Supplies": [
        ("Staples Office India", ["JK Copier A4 Paper Ream 10 Boxes", "Ballpoint Pens"], "HSN 4802 Stationery Invoice"),
        ("Oddy Stationery Distributors", ["Spiral Notebooks", "Sticky Notes Pack", "Binder Clips"], "Office Consumables Tax Invoice"),
        ("Brother International India", ["Laser Toner Cartridge TN-2365", "Drum Unit"], "HSN 8443 Printer Supplies"),
        ("Kokuyo Camlin Ltd", ["Whiteboard Markers Box", "Duster", "Highlighters"], "Stationery Purchase Bill"),
        ("HP Printing Supplies Store", ["Original Ink Cartridge 680 Black", "Photo Paper"], "Printer Consumables Receipt"),
        ("Blue Dart Express Ltd", ["Domestic Priority Document Courier", "AWB Shipment"], "SAC 996812 Courier Services"),
        ("DTDC Express Courier", ["Parcel Dispatch Mumbai Branch", "Packing Envelope"], "Courier Freight Invoice"),
        ("Papergrid Notebooks", ["A4 Ruled Registers", "Archival Box Files", "Folders"], "Office Paper Products"),
        ("3M India Office Division", ["Post-it Flags", "Scotch Packing Tape", "Dispenser"], "Workspace Supplies"),
        ("Godrej Interio Ergonomics", ["Mesh Desk Organizer", "Footrest Stand"], "Office Accessories Bill"),
        ("Amazon Business Office", ["Laminating Pouches", "A4 File Folders", "Desk Calendar"], "Office Supplies Tax Invoice"),
        ("Canon Image Supplies", ["Photocopier Paper 80 GSM", "Stapler Pins"], "Print & Stationery"),
        ("Featherlite Workspace", ["Ergonomic Lumbar Cushion", "Cable Management Tray"], "Office Utility Items"),
        ("Delhivery Logistics B2B", ["Branch Document Kit Dispatch", "Docket Charge"], "Courier Delivery Bill"),
        ("Cello Writing Instruments", ["Gel Pens 50 Pack", "Permanent Markers"], "Stationery Cash Memo"),
        ("Apsara & Nataraj Wholesale", ["Pencils", "Sharpeners", "Erasers", "Scale"], "Drafting Stationery"),
        ("Navneet Education Stationery", ["Conference Pads 100 Units", "ID Lanyards"], "Training Room Supplies"),
        ("Epson EcoTank Ink Depot", ["003 Ink Bottle Set CMYK", "Label Roll"], "Printer Ink Refill"),
        ("Kangaroo Office Tools", ["Heavy Duty Stapler", "Paper Puncher", "Scissors"], "Desk Hardware Supplies"),
        ("Printo Document Services", ["Spiral Binding Manuals", "Business Cards 500 Qty"], "Printing & Stationery"),
        ("Uline Packaging India", ["Corrugated Storage Boxes", "Bubble Wrap Roll"], "Mailroom Supplies"),
        ("Solo Office Folders", ["Display Books 40 Pockets", "Document Tray"], "Filing Supplies"),
        ("Bic Cello Corporate", ["Whiteboard Erasers", "Board Pins", "Glue Sticks"], "Office Supply Receipt"),
        ("Xerox Paper Solutions", ["A3 Bond Paper Pack", "Toner Waste Bottle"], "Print Room Supplies"),
    ],
    "Software & SaaS": [
        ("Zoho Corporation Pvt Ltd", ["Zoho Books Annual Subscription", "CRM Users 10 Seats"], "SAC 998314 SaaS License"),
        ("Atlassian Pty Ltd", ["Jira Software Cloud 25 Users", "Confluence Addon"], "SaaS Monthly Subscription"),
        ("Figma Inc Enterprise", ["Figma Organization Design Seats", "Dev Mode"], "UI Design Software License"),
        ("Slack Technologies LLC", ["Slack Pro Workspace Plan", "Annual Renewal"], "Team Messaging SaaS"),
        ("GitHub Inc", ["GitHub Team Plan 15 Seats", "Copilot Business"], "Developer Platform License"),
        ("Notion Labs Inc", ["Notion Plus Team Workspace", "AI Add-on"], "Knowledge Base SaaS"),
        ("Adobe Systems India", ["Creative Cloud All Apps License", "Acrobat Pro"], "SAC 997331 Software License"),
        ("Freshworks Technologies", ["Freshdesk Pro Helpdesk Seats", "Freddy AI"], "Customer Support SaaS"),
        ("Zoom Video Communications", ["Zoom Workplace Pro Annual", "Large Meeting"], "Video Conferencing SaaS"),
        ("Microsoft India Licensing", ["Microsoft 365 Business Standard", "Teams Phone"], "Productivity Suite License"),
        ("JetBrains s.r.o.", ["PyCharm Professional Renewal", "IntelliJ IDEA"], "IDE Software Subscription"),
        ("Postman API Platform", ["Postman Basic Team Seats", "Mock Calls"], "API Testing SaaS"),
        ("Linear Orbit Inc", ["Linear Plus Workspace Seats", "Issue Tracking"], "Project Management SaaS"),
        ("1Password Business", ["Team Password Vault 20 Seats", "SSO Integration"], "Security SaaS License"),
        ("RazorpayX Payroll SaaS", ["Monthly Payroll Software Fee", "Compliance Module"], "HRMS SaaS Invoice"),
        ("Keka HR Technologies", ["Keka HR & Attendance SaaS", "Per Employee Fee"], "HR Software Subscription"),
        ("Tally Solutions Pvt Ltd", ["TallyPrime TSS Silver Renewal", "GST e-Invoice"], "Accounting Software License"),
        ("Datadog Monitoring Inc", ["APM Host Monitoring", "Log Management Plan"], "Observability SaaS"),
        ("Sentry Software Inc", ["Error Tracking Business Plan", "Replay Quota"], "Application Monitoring SaaS"),
        ("Canva Pty Ltd", ["Canva Teams 5 Members", "Brand Kit Pro"], "Design Software Subscription"),
        ("Grammarly Business", ["Team Writing Assistant Seats", "Tone Guard"], "Productivity SaaS"),
        ("Miro RealtimeBoard", ["Miro Starter Collaborative Board", "5 Editors"], "Whiteboard SaaS"),
        ("DocuSign eSignature", ["Business Pro Envelopes Annual", "Audit Trail"], "Digital Signature SaaS"),
        ("Asana Work Graph", ["Asana Starter 12 Seats", "Timeline View"], "Workflow SaaS Invoice"),
    ],
    "Cloud & Infra": [
        ("Amazon Web Services India", ["AWS EC2 Compute Instances", "S3 Storage", "RDS Postgres"], "SAC 998315 Cloud Hosting"),
        ("Google Cloud India Pvt Ltd", ["GKE Kubernetes Cluster", "Cloud Run", "BigQuery"], "GCP Monthly Cloud Bill"),
        ("Microsoft Azure India", ["Azure App Service", "Managed PostgreSQL", "Blob Storage"], "Cloud Infrastructure Invoice"),
        ("DigitalOcean Cloud LLC", ["Droplets Production Cluster", "Managed Load Balancer"], "Cloud Hosting Tax Invoice"),
        ("Cloudflare Inc", ["Pro Plan WAF & CDN", "Workers Paid Bandwidth"], "Edge Security & DNS Infra"),
        ("Snowflake Computing", ["Cloud Data Warehouse Credits", "Storage TB"], "Data Infrastructure Bill"),
        ("MongoDB Atlas Cloud", ["Dedicated M30 Cluster", "Backup Snapshots"], "Managed Database Cloud"),
        ("Vercel Platform Inc", ["Pro Team Hosting", "Edge Functions Bandwidth"], "Frontend Cloud Hosting"),
        ("Render Cloud Services", ["Web Service Standard", "Managed Postgres Disk"], "PaaS Infrastructure Bill"),
        ("Confluent Cloud Kafka", ["Managed Kafka Brokers", "Network Egress"], "Streaming Infra Invoice"),
        ("Supabase Inc", ["Pro Organization Plan", "Compute Add-on Postgres"], "Backend Cloud Hosting"),
        ("Redis Enterprise Cloud", ["Flexible Cluster 5GB", "High Availability"], "In-Memory Cache Cloud"),
        ("Hetzner Online GmbH", ["Dedicated Bare Metal Server", "NVMe Storage"], "Server Infrastructure Invoice"),
        ("E2E Networks India", ["GPU Cloud Instance A100", "VPC Bandwidth"], "Indian Cloud Infra GST"),
        ("Yotta Data Services", ["Colocation Rack Space", "Cross Connect Fiber"], "Data Center Infrastructure"),
        ("CtrlS Datacenters Ltd", ["Tier-4 Managed Hosting", "Dedicated Firewall"], "Enterprise Infra Invoice"),
        ("Akamai Linode Cloud", ["Dedicated CPU Instances", "Object Storage"], "Cloud Compute Invoice"),
        ("HashiCorp Cloud Platform", ["Terraform Cloud Plus", "Vault Secrets"], "DevOps Infrastructure SaaS"),
        ("Fly.io Infra Platform", ["Dedicated Machines", "Anycast IPv4 Bandwidth"], "Edge Compute Bill"),
        ("Pinecone Vector Cloud", ["Serverless Vector Index", "Read Write Units"], "AI Vector Database Cloud"),
        ("Hugging Face Inference", ["Dedicated GPU Endpoint", "Model Hosting"], "ML Inference Infra"),
        ("Weights & Biases Inc", ["Team ML Experiment Tracking", "Artifact Storage"], "MLOps Cloud Platform"),
        ("Neon Serverless Postgres", ["Scale Compute Hours", "Branch Storage"], "Serverless DB Cloud"),
        ("Oracle Cloud Infrastructure", ["OCI Bare Metal Shape", "Block Volume"], "Enterprise Cloud Infra"),
    ],
    "Hardware": [
        ("Apple India Authorised", ["MacBook Pro 14 M4 24GB", "USB-C Power Adapter"], "HSN 8471 Laptop Hardware"),
        ("Dell Technologies India", ["UltraSharp 27 4K Monitor", "Thunderbolt Dock"], "Computer Peripheral Invoice"),
        ("Lenovo India Pvt Ltd", ["ThinkPad X1 Carbon Gen 12", "3-Year Onsite Warranty"], "IT Hardware Tax Invoice"),
        ("Logitech Asia Pacific", ["MX Master 3S Wireless Mouse", "MX Mechanical Keyboard"], "Computer Accessories HSN 8471"),
        ("Cisco Systems India", ["Catalyst Gigabit PoE Switch", "SFP Transceiver"], "Networking Hardware Invoice"),
        ("TP-Link India Enterprise", ["Omada Wi-Fi 6 Ceiling Access Point", "Router"], "Network Equipment Bill"),
        ("Samsung Electronics Display", ["32-inch Curved Business Monitor", "HDMI Cable"], "Display Hardware Invoice"),
        ("Western Digital Sandisk", ["2TB NVMe External SSD", "Memory Card"], "Storage Hardware Receipt"),
        ("APC Schneider Electric", ["Back-UPS Pro 1500VA", "Surge Protector"], "Power Backup Hardware"),
        ("Jabra GN Audio India", ["Evolve2 65 Wireless ANC Headset", "Charging Stand"], "Conferencing Hardware"),
        ("Poly HP Conferencing", ["Studio USB Video Bar", "Conference Mic"], "Meeting Room AV Hardware"),
        ("Synology NAS Systems", ["DS923+ 4-Bay NAS Enclosure", "Enterprise HDD"], "Storage Server Hardware"),
        ("Ubiquiti Networks Store", ["UniFi Dream Machine Pro", "Cat6 Patch Cables"], "Network Rack Hardware"),
        ("HP India Sales Pvt Ltd", ["EliteBook 840 G11 Laptop", "Laptop Sleeve"], "HSN 8471 Workstation"),
        ("Crucial Micron Memory", ["32GB DDR5 SODIMM RAM Upgrade", "SSD Kit"], "PC Component Hardware"),
        ("Belkin International", ["11-in-1 USB-C Hub Adapter", "DisplayPort Cable"], "Hardware Dongle Receipt"),
        ("Keychron Mechanical Labs", ["K8 Pro Wireless Keyboard", "Wrist Rest"], "Developer Keyboard Hardware"),
        ("LG Business Solutions", ["DualUp Ergonomic Monitor", "VESA Arm"], "IT Monitor Hardware"),
        ("Hikvision Security India", ["4MP IP Dome Camera", "NVR 8-Channel"], "Office Security Hardware"),
        ("ASUS India Commercial", ["ExpertBook Business Laptop", "Docking Station"], "IT Asset Purchase"),
        ("Seagate Technology", ["IronWolf 8TB NAS Hard Drive", "SATA Cable"], "Backup Storage Hardware"),
        ("Razer / Anker Tech Store", ["GaN 100W Charger", "Braided Thunderbolt Cable"], "IT Peripheral Receipt"),
        ("Epson Business Projectors", ["Full HD Laser Conference Projector", "Mount"], "Conference Room Hardware"),
        ("BenQ India Pvt Ltd", ["PD2705U Designer Monitor", "Calibration Hood"], "Display Hardware Tax Invoice"),
    ],
    "Marketing": [
        ("Google India Ads Billing", ["Google Search Ads Campaign", "Display Retargeting"], "SAC 998361 Digital Advertising"),
        ("Meta Platforms Ireland Ads", ["Instagram Lead Gen Ads", "Facebook Awareness"], "Social Media Advertising"),
        ("LinkedIn Singapore Ads", ["Sponsored InMail B2B Campaign", "Lead Forms"], "B2B Performance Marketing"),
        ("HubSpot Growth Marketing", ["Marketing Hub Pro Tier", "Email Automation"], "Growth Marketing Platform"),
        ("Mailchimp Intuit", ["Audience Contacts Email Blast", "Campaign Analytics"], "Email Marketing Invoice"),
        ("Eventbrite & TechSummit", ["Booth Sponsorship Package", "2 Exhibitor Passes"], "Trade Show Event Marketing"),
        ("Vistaprint India Marketing", ["Roll-Up Standee Banners", "Event Brochures"], "Print Promotional Material"),
        ("YourStory Media Pvt Ltd", ["Sponsored Brand Story Feature", "Newsletter Banner"], "PR & Media Sponsorship"),
        ("Semrush Inc", ["SEO Guru Subscription", "Keyword Research Suite"], "SEO Marketing Tool"),
        ("Ahrefs Pte Ltd", ["Site Explorer Standard Plan", "Backlink Audit"], "Digital Marketing SaaS"),
        ("BrandCraft Creative Agency", ["Product Launch Video Reel", "Motion Graphics"], "Creative Agency Retainer"),
        ("Razorpay Merchandise Co", ["Branded T-Shirts & Hoodies", "Swag Welcome Kit"], "Promotional Swag Invoice"),
        ("OOH Billboard Media India", ["Airport Digital Signage Hoarding", "7 Days Slot"], "Outdoor Advertising Bill"),
        ("YouTube Creator Sponsorship", ["Tech Channel Brand Integration", "Campaign Fee"], "Influencer Marketing Invoice"),
        ("Podcast Network India", ["Mid-Roll Audio Ad Placement", "4 Episodes"], "Media Buying Invoice"),
        ("Typeform SL", ["Marketing Lead Capture Surveys", "Plus Annual"], "Lead Gen Tool"),
        ("Webflow Enterprise", ["Marketing Landing Page Hosting", "CMS Plan"], "Brand Website Marketing"),
        ("SocialBee Media Agency", ["Monthly Social Media Management", "Ad Creatives"], "Agency Marketing Retainer"),
        ("NASSCOM Summit Expo", ["Startup Kiosk Sponsorship", "Branding Backdrop"], "Conference Sponsorship"),
        ("AdRoll Retargeting", ["Cross-Channel Display Campaign", "Impressions"], "Paid Media Invoice"),
        ("Loom & Wistia Video", ["Marketing Video Hosting Analytics", "Lead Gate"], "Video Marketing Platform"),
        ("PrintStop Promotional", ["Custom Tote Bags 200 Qty", "Event Flyers"], "Event Collateral Print"),
        ("Quora Ads Platform", ["Developer Audience Click Campaign", "CPC Spend"], "Performance Ads Invoice"),
        ("Sprout Social Inc", ["Social Analytics & Publishing", "Marketing Seat"], "Brand Management Tool"),
    ],
    "Professional Services": [
        ("Khaitan & Partners LLP", ["Vendor MSA Contract Drafting", "Legal Review"], "SAC 998211 Legal Advisory"),
        ("ClearTax Defmacro Advisory", ["Monthly GST Return Filing GSTR-1/3B", "TDS Return"], "CA & Tax Compliance Service"),
        ("BDO India LLP Chartered", ["Statutory Financial Audit FY26", "Tax Opinion"], "SAC 998221 Accounting Audit"),
        ("Shardul Amarchand Legal", ["IP Trademark Registration Filing", "Legal Counsel"], "Intellectual Property Legal Fee"),
        ("Razorpay Compliance Desk", ["ROC Annual Filing MGT-7", "Secretarial Audit"], "Corporate Compliance Service"),
        ("CertIn Security Auditors", ["VAPT Penetration Testing Report", "SOC2 Readiness"], "Cybersecurity Audit Fee"),
        ("KPMG Advisory India", ["Transfer Pricing Benchmark Study", "Tax Advisory"], "Management Consulting Bill"),
        ("Deloitte Haskins & Sells", ["Internal Control Review", "GST Reconciliation"], "Audit Assurance Fee"),
        ("Vakilsearch LegalTech", ["NDA & Employment Agreement Pack", "Stamp Duty"], "Legal Documentation Fee"),
        ("Randstad Executive Search", ["Senior Engineer Recruitment Fee", "Placement"], "Talent Consulting Invoice"),
        ("Mehta & Associates CA", ["Quarterly Bookkeeping Retainer", "Balance Sheet"], "Chartered Accountant Fee"),
        ("ISO Certification Bureau", ["ISO 27001 Surveillance Audit", "Certificate Fee"], "Compliance Audit Service"),
        ("ThoughtWorks Advisory", ["Architecture Review Workshop", "2 Days Consulting"], "Technical Advisory Retainer"),
        ("Zolvit Corporate Filings", ["DIN KYC & Board Resolution", "CS Retainership"], "Company Secretary Service"),
        ("Grant Thornton Bharat", ["Due Diligence Tax Report", "Advisory Hours"], "Professional Consulting Bill"),
        ("Phoenix Trademark Attorneys", ["Patent Prior Art Search", "Provisional Filing"], "Patent Attorney Invoice"),
        ("PeopleStrong HR Advisory", ["POSH Compliance Training", "HR Policy Manual"], "HR Consulting Service"),
        ("EY Assurance LLP", ["Financial Due Diligence", "GST Health Check"], "Professional Audit Fee"),
        ("Nishith Desai Associates", ["Cross-Border SaaS Tax Opinion", "FEMA Review"], "Legal Counsel Invoice"),
        ("Payroll & Labour Law Consultants", ["PF ESIC Monthly Compliance", "Shop Act"], "Labour Law Advisory"),
        ("Design & UX Research Studio", ["Usability Study 10 Participants", "Audit Deck"], "UX Consulting Service"),
        ("Translations & Localization LLP", ["Hindi & Tamil Legal Docs Translation"], "Professional Translation Fee"),
        ("Valuation Advisors Pvt Ltd", ["409A / DCF Share Valuation Report", "Merchant Banker"], "Financial Valuation Service"),
        ("Apex Insolvency & Legal", ["Vendor Arbitration Notice", "Counsel Appearance"], "Legal Retainer Invoice"),
    ],
    "Other": [
        ("Urban Company Facility", ["Deep Office AC Servicing", "Filter Cleaning"], "Office Maintenance Service"),
        ("Bisleri International", ["20L Drinking Water Jars 30 Qty", "Dispenser Rent"], "Pantry Water Supply"),
        ("BESCOM Electricity Utility", ["Monthly Commercial Power Bill", "Meter Charges"], "Electricity Utility Receipt"),
        ("Airtel Business Fiber", ["Leased Line Broadband Renewal", "Static IP"], "Telecom Utility Bill"),
        ("JioFiber Enterprise", ["Office High Speed Internet", "Router Rental"], "Internet Utility Receipt"),
        ("Sis Security Services", ["Monthly Office Guard Shift", "Access Control"], "Facility Security Bill"),
        ("PestControl India Service", ["Quarterly Commercial Pest Control", "Sanitization"], "Facility Maintenance Receipt"),
        ("BigBasket Business Pantry", ["Tissue Boxes", "Handwash", "Garbage Bags"], "Housekeeping Consumables"),
        ("DMart Ready Retail", ["Detergent", "Floor Cleaner", "Paper Towels"], "General Retail Receipt"),
        ("Reliance Smart Superstore", ["Extension Cord", "Batteries", "Cleaning Mop"], "General Store Purchase"),
        ("More Megastore Retail", ["First Aid Kit Refill", "Bandages", "Antiseptic"], "Office First Aid Supplies"),
        ("Apollo Pharmacy India", ["Office Medical Kit Medicines", "Thermometer"], "Pharmacy Receipt"),
        ("Eureka Forbes Aquaguard", ["RO Water Purifier AMC Renewal", "Membrane Filter"], "Appliance Maintenance Bill"),
        ("Kone Elevator Maintenance", ["Quarterly Lift Service Contract", "Inspection"], "Building Maintenance Bill"),
        ("FlowerAura Corporate Gifts", ["Employee Welcome Bouquet", "Greeting Card"], "Miscellaneous Gifting"),
        ("Archies Corporate Gifting", ["Farewell Plaque & Trophy", "Gift Wrap"], "Miscellaneous Expense"),
        ("Dunzo Local Errand", ["Office Key Duplicate Delivery", "Urgent Pickup"], "Local Messenger Receipt"),
        ("MR DIY Hardware Store", ["Wall Hooks", "Adhesive Tape", "Door Stopper"], "General Utility Store"),
        ("99 Speedmart General", ["Trash Liners", "Air Freshener", "Microfiber Cloth"], "General Retail Store"),
        ("KK Mart Superstore", ["Umbrella", "Torch", "AA Alkaline Batteries"], "General Store Cash Bill"),
        ("Popular Bookstore & Mart", ["Gift Voucher", "Wrapping Paper", "Tape"], "General Retail Receipt"),
        ("Watsons Personal Care", ["Hand Sanitizer Bulk", "Face Masks", "Tissues"], "Hygiene Supplies Receipt"),
        ("Act Fibernet Corporate", ["Backup Office Internet Link", "Data Plan"], "Broadband Utility Bill"),
        ("Tata Play Fiber", ["Conference Room Wi-Fi Backup", "Monthly Plan"], "Telecom Utility Invoice"),
    ],
}

# Rules to cleanly map real SROIE merchant/text receipts into SpendFlow categories
SROIE_CATEGORY_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("Meals", ("cafe", "coffee", "bakery", "cake", "bistro", "restaurant", "restoran", "kedai kopi", "kopitiam", "food", "kitchen", "chicken", "pizza", "sushi", "tea", "toast", "noodle", "dim sum", "curry", "grill", "burger", "dining", "nasi", "laksa", "bread", "confectionery")),
    ("Office Supplies", ("stationery", "book", "pustaka", "paper", "print", "photostat", "ink", "toner", "copy", "pen ", "office", "trading sdn bhd", "packaging")),
    ("Hardware", ("hardware", "mr. d.i.y", "mr diy", "diy", "electrical", "electronic", "computer", "pc ", "cable", "lighting", "tool", "paint", "plumbing", "timber", "screw", "battery")),
    ("Travel", ("petrol", "petronas", "shell", "caltex", "bhp", "station", "parking", "toll", "hotel", "inn", "resort", "transport", "express", "taxi", "auto", "tyre", "workshop")),
    ("Other", ("mart", "speedmart", "supermarket", "hypermarket", "pharmacy", "guardian", "watsons", "giant", "tesco", "aeon", "cold storage", "familymart", "7-eleven", "kk super", "kedai ubat")),
]


def _infer_sroie_category(company: str, ocr_text: str) -> str | None:
    blob = f"{company} {ocr_text}".lower()
    for category, keywords in SROIE_CATEGORY_RULES:
        if any(kw in blob for kw in keywords):
            return category
    return None


def _build_synthetic_samples(rng: random.Random) -> tuple[list[str], list[str]]:
    texts: list[str] = []
    labels: list[str] = []
    gst_notes = [
        "Tax Invoice CGST 9% SGST 9% INR",
        "GSTIN Verified Billing Amount INR",
        "Corporate Expense Receipt Total Payable",
        "Invoice No INV-2026 Subtotal Tax Total",
    ]
    for category, entries in SYNTHETIC_BANK.items():
        for idx, (vendor, items, note) in enumerate(entries):
            doc = f"{vendor} | {' ; '.join(items)} | {note} | {gst_notes[idx % len(gst_notes)]}"
            texts.append(doc)
            labels.append(category)
    # Shuffle deterministically before split
    combined = list(zip(texts, labels, strict=True))
    rng.shuffle(combined)
    return [c[0] for c in combined], [c[1] for c in combined]


def _load_sroie_samples(max_per_class: int = 45) -> tuple[list[str], list[str]]:
    """Load balanced real SROIE 2019 training texts via Hugging Face `rth/sroie-2019-v2`."""
    try:
        os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
        from datasets import load_dataset

        ds = load_dataset("rth/sroie-2019-v2", split="train")
        texts: list[str] = []
        labels: list[str] = []
        per_class_counts: dict[str, int] = {}
        for row in ds:
            objs = row.get("objects") or {}
            entities = objs.get("entities") or {}
            company = str(entities.get("company") or "").strip()
            ocr_lines = objs.get("text") or []
            ocr_joined = " ".join(str(x) for x in ocr_lines)
            cat = _infer_sroie_category(company, ocr_joined)
            if cat is None:
                continue
            if per_class_counts.get(cat, 0) >= max_per_class:
                continue
            sample_text = f"{company} | {ocr_joined[:800]}".strip()
            if len(sample_text) >= 12:
                texts.append(sample_text)
                labels.append(cat)
                per_class_counts[cat] = per_class_counts.get(cat, 0) + 1
        return texts, labels
    except Exception as exc:
        logger.warning("Could not load SROIE training split (%s); continuing with synthetic corpus.", exc)
        return [], []


def train_and_log_categorizer(
    *,
    use_sroie: bool = True,
    max_sroie_per_class: int = 45,
    test_size: float = 0.25,
    random_state: int = 42,
    artifact_path: str | None = None,
    mlflow_tracking_uri: str | None = None,
) -> dict[str, Any]:
    """
    Train TfidfVectorizer + LogisticRegression expense categorizer on synthetic + SROIE data,
    log params, metrics, and model to MLflow, and persist joblib + metrics JSON.
    """
    settings = get_settings()
    out_path = Path(artifact_path or settings.model_artifact_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tracking_uri = mlflow_tracking_uri or settings.mlflow_tracking_uri
    if tracking_uri.startswith("file:"):
        os.environ.setdefault("MLFLOW_ALLOW_FILE_STORE", "true")
    elif tracking_uri.startswith("sqlite:///"):
        db_file = tracking_uri.removeprefix("sqlite:///")
        if db_file:
            Path(db_file).parent.mkdir(parents=True, exist_ok=True)

    rng = random.Random(random_state)
    syn_texts, syn_labels = _build_synthetic_samples(rng)
    sroie_texts, sroie_labels = _load_sroie_samples(max_sroie_per_class) if use_sroie else ([], [])

    all_texts = syn_texts + sroie_texts
    all_labels = syn_labels + sroie_labels

    X_train, X_val, y_train, y_val = train_test_split(
        all_texts,
        all_labels,
        test_size=test_size,
        random_state=random_state,
        stratify=all_labels,
    )

    ngram_range = (1, 2)
    max_features = 6000
    c_reg = 3.0

    pipeline = Pipeline(
        [
            (
                "tfidf",
                TfidfVectorizer(
                    ngram_range=ngram_range,
                    max_features=max_features,
                    sublinear_tf=True,
                    lowercase=True,
                    strip_accents="unicode",
                ),
            ),
            (
                "clf",
                LogisticRegression(
                    C=c_reg,
                    max_iter=1000,
                    class_weight="balanced",
                    random_state=random_state,
                ),
            ),
        ]
    )

    pipeline.fit(X_train, y_train)
    train_preds = pipeline.predict(X_train)
    val_preds = pipeline.predict(X_val)

    train_acc = float(accuracy_score(y_train, train_preds))
    val_acc = float(accuracy_score(y_val, val_preds))
    val_macro_f1 = float(f1_score(y_val, val_preds, average="macro", zero_division=0))
    val_weighted_f1 = float(f1_score(y_val, val_preds, average="weighted", zero_division=0))
    per_class = classification_report(y_val, val_preds, output_dict=True, zero_division=0)

    mlflow.set_tracking_uri(tracking_uri)
    mlflow.set_experiment("spendflow-expense-categorizer")

    with mlflow.start_run(run_name="tfidf_logreg_synthetic_plus_sroie") as run:
        mlflow.log_params(
            {
                "vectorizer": "TfidfVectorizer",
                "ngram_range": str(ngram_range),
                "max_features": max_features,
                "classifier": "LogisticRegression",
                "C": c_reg,
                "class_weight": "balanced",
                "synthetic_samples": len(syn_texts),
                "sroie_samples": len(sroie_texts),
                "total_samples": len(all_texts),
                "train_samples": len(X_train),
                "val_samples": len(X_val),
                "random_state": random_state,
            }
        )
        mlflow.log_metrics(
            {
                "train_accuracy": round(train_acc, 4),
                "val_accuracy": round(val_acc, 4),
                "val_macro_f1": round(val_macro_f1, 4),
                "val_weighted_f1": round(val_weighted_f1, 4),
            }
        )
        mlflow.sklearn.log_model(pipeline, name="expense_categorizer_model")
        run_id = run.info.run_id

    joblib.dump(pipeline, out_path)
    reload_categorizer_cache()

    metrics_payload: dict[str, Any] = {
        "mlflow_run_id": run_id,
        "mlflow_tracking_uri": tracking_uri,
        "artifact_path": str(out_path),
        "synthetic_samples": len(syn_texts),
        "sroie_samples": len(sroie_texts),
        "total_samples": len(all_texts),
        "train_samples": len(X_train),
        "val_samples": len(X_val),
        "train_accuracy": round(train_acc, 4),
        "val_accuracy": round(val_acc, 4),
        "val_macro_f1": round(val_macro_f1, 4),
        "val_weighted_f1": round(val_weighted_f1, 4),
        "per_class_f1": {
            k: round(float(v["f1-score"]), 4)
            for k, v in per_class.items()
            if isinstance(v, dict) and "f1-score" in v
        },
    }
    meta_path = out_path.with_suffix(".metrics.json")
    meta_path.write_text(json.dumps(metrics_payload, indent=2), encoding="utf-8")
    return metrics_payload


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    summary = train_and_log_categorizer()
    print(json.dumps(summary, indent=2))
