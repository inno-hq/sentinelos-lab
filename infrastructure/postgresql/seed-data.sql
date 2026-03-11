-- ================================================================
-- SentinelOS Lab — E-Commerce Database Schema + Seed Data
-- ================================================================

-- ── Schema ──────────────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS products (
    id         SERIAL PRIMARY KEY,
    name       VARCHAR(255) NOT NULL,
    description TEXT,
    price      DECIMAL(10,2) NOT NULL,
    category   VARCHAR(100) NOT NULL,
    image_url  VARCHAR(500),
    stock      INTEGER DEFAULT 100,
    created_at TIMESTAMP DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS orders (
    id         UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    session_id VARCHAR(255) NOT NULL,
    status     VARCHAR(50)  DEFAULT 'pending',
    total      DECIMAL(10,2),
    items      JSONB,
    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS payments (
    id         UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    order_id   UUID REFERENCES orders(id),
    amount     DECIMAL(10,2),
    status     VARCHAR(50) DEFAULT 'pending',
    method     VARCHAR(50),
    created_at TIMESTAMP DEFAULT NOW()
);

CREATE INDEX idx_orders_session    ON orders(session_id);
CREATE INDEX idx_orders_status     ON orders(status);
CREATE INDEX idx_payments_order    ON payments(order_id);
CREATE INDEX idx_products_category ON products(category);

-- ── Seed Data — 50 Products ─────────────────────────────────────

INSERT INTO products (name, description, price, category, stock) VALUES
-- Electronics (10)
('Wireless Earbuds Pro',         'Active noise cancellation, 24h battery life',        79.99,  'Electronics', 150),
('USB-C Hub 7-in-1',             'HDMI, USB 3.0, SD card, PD charging',                34.99,  'Electronics', 200),
('Mechanical Keyboard',          'Cherry MX Blue switches, RGB backlight',              89.99,  'Electronics', 80),
('4K Webcam',                    '8MP sensor, auto-focus, built-in mic',                59.99,  'Electronics', 120),
('Portable SSD 1TB',             'USB 3.2 Gen 2, 1050MB/s read speed',                 99.99,  'Electronics', 90),
('Smart Watch Lite',             'Heart rate, sleep tracking, 7-day battery',           149.99, 'Electronics', 70),
('Bluetooth Speaker',            'IPX7 waterproof, 360° sound, 12h battery',            44.99,  'Electronics', 180),
('Wireless Charging Pad',        'Qi compatible, 15W fast charge, LED indicator',       24.99,  'Electronics', 250),
('Noise Canceling Headphones',   'Over-ear, 40mm drivers, foldable design',            129.99, 'Electronics', 60),
('Mini Drone with Camera',       '1080p camera, 20min flight time, GPS return',        199.99, 'Electronics', 40),

-- Books (10)
('Clean Code',                   'Robert C. Martin — Software craftsmanship guide',     39.99,  'Books', 300),
('Designing Data-Intensive Apps','Martin Kleppmann — Distributed systems bible',        44.99,  'Books', 250),
('The Pragmatic Programmer',     'David Thomas & Andrew Hunt — Career classic',         42.99,  'Books', 280),
('System Design Interview',      'Alex Xu — Ace your system design interviews',         35.99,  'Books', 200),
('Site Reliability Engineering', 'Google SRE team — How Google runs production',        49.99,  'Books', 150),
('Kubernetes in Action',         'Marko Lukša — Complete K8s guide',                    54.99,  'Books', 120),
('Building Microservices',       'Sam Newman — Designing fine-grained systems',         47.99,  'Books', 160),
('The Phoenix Project',          'Gene Kim — DevOps novel',                             29.99,  'Books', 350),
('Observability Engineering',    'Charity Majors — Modern monitoring guide',            39.99,  'Books', 140),
('Staff Engineer',               'Will Larson — Leadership beyond management',          34.99,  'Books', 180),

-- Clothing (10)
('Dev T-Shirt — Git Push',       '100% cotton, unisex, available S-XXL',                24.99,  'Clothing', 400),
('Kubernetes Hoodie',            'Heavyweight fleece, embroidered K8s logo',             59.99,  'Clothing', 120),
('SRE Beanie',                   'Acrylic knit, one size fits most',                    19.99,  'Clothing', 300),
('Cloud Native Cap',             'Adjustable snapback, breathable mesh',                22.99,  'Clothing', 250),
('DevOps Socks Pack',            '3-pair pack, CI/CD pipeline pattern',                 14.99,  'Clothing', 500),
('Microservices Polo',           'Quick-dry fabric, embroidered logo',                  39.99,  'Clothing', 180),
('Debug Mode Sweatpants',        'Fleece-lined, elastic waist, side pockets',           44.99,  'Clothing', 150),
('Terminal Green Jacket',        'Lightweight shell, retro terminal green accent',      69.99,  'Clothing', 80),
('Open Source Scarf',            'Merino wool blend, OSI logo pattern',                 29.99,  'Clothing', 200),
('Incident Response Vest',      'High-vis orange, reflective strips, many pockets',    34.99,  'Clothing', 100),

-- Home (10)
('Standing Desk Mat',            'Anti-fatigue, beveled edges, 20x34 inches',           39.99,  'Home', 200),
('Monitor Light Bar',            'Asymmetric optics, no screen glare, USB powered',     49.99,  'Home', 150),
('Cable Management Kit',         '50-piece set, clips, ties, sleeves, labels',          19.99,  'Home', 400),
('Ergonomic Footrest',           'Adjustable angle, textured surface, non-slip base',   29.99,  'Home', 180),
('Desk Plant — Succulent Set',   'Set of 3 low-maintenance succulents in pots',         24.99,  'Home', 220),
('Whiteboard Planner',           'Monthly + weekly sections, magnetic, 24x36 inches',   34.99,  'Home', 160),
('Privacy Screen Filter',        'Anti-glare, 27-inch, easy mount',                     44.99,  'Home', 100),
('Laptop Stand Adjustable',      'Aluminum alloy, foldable, ventilated design',         39.99,  'Home', 170),
('Blue Light Glasses',           'Anti-fatigue lenses, lightweight titanium frame',      29.99,  'Home', 250),
('USB Desk Fan',                 'Quiet brushless motor, 3 speeds, pivoting head',      16.99,  'Home', 300),

-- Sports (10)
('Yoga Mat Premium',             'Non-slip TPE, 6mm thick, alignment lines',            34.99,  'Sports', 200),
('Resistance Bands Set',         '5 bands, door anchor, ankle straps, carry bag',       24.99,  'Sports', 350),
('Water Bottle Insulated',       'Stainless steel, 32oz, keeps cold 24h / hot 12h',    27.99,  'Sports', 400),
('Jump Rope Speed',              'Ball bearings, adjustable cable, foam handles',        14.99,  'Sports', 300),
('Foam Roller',                  'High-density EVA, 18 inches, trigger point grid',     22.99,  'Sports', 250),
('Dumbbell Set Adjustable',      '5-25 lbs each, quick-lock mechanism',                 89.99,  'Sports', 60),
('Running Belt',                 'Fits phones up to 6.7", bounce-free, reflective',     19.99,  'Sports', 280),
('Pull-Up Bar Doorway',          'No screws needed, padded grips, 300lb capacity',      29.99,  'Sports', 150),
('Compression Sleeves',          'Graduated compression, moisture-wicking, pair',        16.99,  'Sports', 350),
('Gym Towel Microfiber',         'Quick-dry, antibacterial, 16x32 inches',              12.99,  'Sports', 500);
