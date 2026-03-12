"""
Pool School — by Glistening Water Pool Services
Flask server for Railway deployment with PostgreSQL
"""

import os, io, json, base64, datetime, secrets, string
from flask import Flask, request, jsonify, send_file, make_response
import psycopg2
import psycopg2.extras
from reportlab.lib.pagesizes import letter
from reportlab.lib.units import inch
from reportlab.lib import colors
from reportlab.pdfgen import canvas as rl_canvas
from reportlab.lib.utils import ImageReader

app = Flask(__name__, static_folder=None)

# ══════════════════════════════════════════════════════════════════
#  DATABASE
# ══════════════════════════════════════════════════════════════════

def get_db():
    conn = psycopg2.connect(
        os.environ['DATABASE_URL'],
        cursor_factory=psycopg2.extras.RealDictCursor,
        sslmode='require'
    )
    return conn

def init_db():
    db = get_db(); cur = db.cursor()
    cur.execute("""
    CREATE TABLE IF NOT EXISTS students (
        id          SERIAL PRIMARY KEY,
        name        TEXT NOT NULL,
        address     TEXT,
        phone       TEXT,
        email       TEXT,
        token       TEXT NOT NULL UNIQUE,
        notes       TEXT,
        created_at  TIMESTAMPTZ DEFAULT NOW()
    );

    CREATE TABLE IF NOT EXISTS pools (
        id          SERIAL PRIMARY KEY,
        student_id  INTEGER NOT NULL UNIQUE REFERENCES students(id) ON DELETE CASCADE,
        shape       TEXT,
        type        TEXT,
        surface     TEXT,
        sanitizer   TEXT,
        gallons     INTEGER,
        depth       REAL,
        spa         TEXT,
        year_built  INTEGER,
        notes       TEXT
    );

    CREATE TABLE IF NOT EXISTS equipment (
        id          SERIAL PRIMARY KEY,
        student_id  INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
        category    TEXT NOT NULL,
        type        TEXT NOT NULL,
        brand       TEXT,
        model       TEXT,
        serial      TEXT,
        year        INTEGER,
        condition   TEXT DEFAULT 'good',
        how_to      TEXT,
        notes       TEXT,
        sort_order  INTEGER DEFAULT 0
    );

    CREATE TABLE IF NOT EXISTS valves (
        id          SERIAL PRIMARY KEY,
        student_id  INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
        label       TEXT NOT NULL,
        location    TEXT,
        position_open   TEXT,
        position_closed TEXT,
        position_notes  TEXT,
        sort_order  INTEGER DEFAULT 0
    );

    CREATE TABLE IF NOT EXISTS photos (
        id           SERIAL PRIMARY KEY,
        entity_type  TEXT NOT NULL,
        entity_id    INTEGER NOT NULL,
        data         BYTEA NOT NULL,
        mime_type    TEXT DEFAULT 'image/jpeg',
        caption      TEXT,
        created_at   TIMESTAMPTZ DEFAULT NOW()
    );

    CREATE INDEX IF NOT EXISTS idx_equipment_student ON equipment(student_id);
    CREATE INDEX IF NOT EXISTS idx_valves_student ON valves(student_id);
    CREATE INDEX IF NOT EXISTS idx_photos_entity ON photos(entity_type, entity_id);
    CREATE INDEX IF NOT EXISTS idx_students_token ON students(token);
    """)
    db.commit(); cur.close(); db.close()

def make_token(length=8):
    chars = string.ascii_lowercase + string.digits
    return ''.join(secrets.choice(chars) for _ in range(length))

def get_student_full(cur, student_id):
    cur.execute("SELECT * FROM students WHERE id=%s", [student_id])
    s = dict(cur.fetchone() or {})
    if not s: return None
    cur.execute("SELECT * FROM pools WHERE student_id=%s", [student_id])
    s['pool'] = dict(cur.fetchone() or {})
    cur.execute("SELECT * FROM equipment WHERE student_id=%s ORDER BY sort_order,id", [student_id])
    equip = [dict(r) for r in cur.fetchall()]
    for eq in equip:
        cur.execute("SELECT id,mime_type,caption FROM photos WHERE entity_type='equipment' AND entity_id=%s ORDER BY id", [eq['id']])
        eq['photos'] = [dict(r) for r in cur.fetchall()]
    s['equipment'] = equip
    cur.execute("SELECT * FROM valves WHERE student_id=%s ORDER BY sort_order,id", [student_id])
    valves = [dict(r) for r in cur.fetchall()]
    for v in valves:
        cur.execute("SELECT id,mime_type,caption FROM photos WHERE entity_type='valve' AND entity_id=%s ORDER BY id", [v['id']])
        v['photos'] = [dict(r) for r in cur.fetchall()]
    s['valves'] = valves
    if s['pool'].get('id'):
        cur.execute("SELECT id,mime_type,caption FROM photos WHERE entity_type='pool' AND entity_id=%s ORDER BY id LIMIT 1", [s['pool']['id']])
        s['pool']['photos'] = [dict(r) for r in cur.fetchall()]
    return s

def decode_photo(b64_str):
    try:
        if ',' in b64_str: b64_str = b64_str.split(',',1)[1]
        raw = base64.b64decode(b64_str)
        try:
            from PIL import Image as PILImage
            img = PILImage.open(io.BytesIO(raw))
            MAX = 1200
            if img.width > MAX or img.height > MAX:
                img.thumbnail((MAX,MAX))
                out = io.BytesIO()
                img.save(out,'JPEG',quality=82)
                return out.getvalue()
        except ImportError: pass
        return raw
    except: return None

def serial_date(obj):
    if isinstance(obj,(datetime.date,datetime.datetime)): return obj.isoformat()
    if isinstance(obj,memoryview): return None
    raise TypeError(f"Type {type(obj)} not serializable")

def jresp(data, status=200):
    resp = make_response(json.dumps(data, default=serial_date), status)
    resp.headers['Content-Type'] = 'application/json'
    return resp

# ══════════════════════════════════════════════════════════════════
#  PDF WORKBOOK
# ══════════════════════════════════════════════════════════════════

NAVY=colors.HexColor('#0A1628'); NAVY2=colors.HexColor('#0F2E4A')
BLUE=colors.HexColor('#1A6FD4'); CYAN=colors.HexColor('#00C8E8')
TEAL=colors.HexColor('#00A896'); AMBER=colors.HexColor('#F5A623')
RED=colors.HexColor('#E8445A'); GREEN=colors.HexColor('#27C27B')
LTBLUE=colors.HexColor('#E0EAF8'); LTGREEN=colors.HexColor('#E0F5EC')
LTAMBER=colors.HexColor('#FEF5E4'); LTRED=colors.HexColor('#FDEAED')
LTGRAY=colors.HexColor('#F4F7FB'); MIDGRAY=colors.HexColor('#DDE5EF')
DKGRAY=colors.HexColor('#6B84A3'); TEXT=colors.HexColor('#1A2840')
WHITE=colors.white
W,H=letter

SANITIZER_INFO = {
    'Salt / SWG': {
        'headline':'Salt Water Generator (SWG)',
        'desc':'Your pool uses a Salt Water Generator that converts dissolved salt into chlorine through electrolysis — giving you softer water with fewer manual chemical additions.',
        'pros':['Soft, silky water feel','Automated chlorine production','Lower long-term chemical costs','Less eye and skin irritation'],
        'care':['Test salt levels monthly — target 2,700–3,400 ppm','Clean salt cell every 3–4 months','Maintain pH 7.2–7.6','Check cell output annually'],
    },
    'Chlorine': {
        'headline':'Traditional Chlorine Sanitization',
        'desc':'Your pool uses traditional chlorine — the most proven and widely used pool sanitization method. Chlorine kills bacteria, viruses, and algae to keep your water safe and clear.',
        'pros':['Proven, reliable effectiveness','Widely available chemicals','Easy to test and adjust','Cost-effective'],
        'care':['Test free chlorine 2–3x per week (target 1.0–3.0 ppm)','Add tablets to floater or feeder','Shock weekly or after heavy use','Keep CYA 30–50 ppm'],
    },
    'Bromine': {
        'headline':'Bromine Sanitization',
        'desc':'Your pool uses bromine — especially effective in warmer water and at higher pH levels.',
        'pros':['Effective over wider pH range','Less irritating odor','Stable in hot water','Gentler on eyes'],
        'care':['Test 2–3x per week (target 3.0–5.0 ppm)','Use tablets in floater or feeder','Shock monthly with non-chlorine oxidizer','Never mix with chlorine'],
    },
    'Mineral': {
        'headline':'Mineral Sanitization System',
        'desc':'Your pool uses silver and copper mineral ions supplemented with a small amount of chlorine for a gentler swimming experience.',
        'pros':['Gentler on eyes and skin','Lower chlorine demand','Natural mineral-based','Reduced chemical odor'],
        'care':['Maintain chlorine residual 0.5–1.0 ppm','Replace mineral cartridge every 6 months','Test chemistry weekly','Shock monthly'],
    },
    'UV': {
        'headline':'Ultraviolet (UV) Sanitization',
        'desc':'Your pool uses UV light to destroy bacteria and chloramines on contact — dramatically reducing chemical needs.',
        'pros':['Destroys chloramines','Reduces chemical usage up to 50%','Excellent water clarity','No chemical byproducts'],
        'care':['Replace UV bulb annually','Maintain chlorine residual 0.5–1.5 ppm','Clean quartz sleeve every 3 months','Test chemistry weekly'],
    },
    'Biguanide': {
        'headline':'Biguanide (Chlorine-Free) System',
        'desc':'Your pool uses PHMB — a completely chlorine-free sanitizer. Never add chlorine to a biguanide pool.',
        'pros':['100% chlorine-free','No odor or eye irritation','Stable in heat and sunlight','Soft water feel'],
        'care':['Test PHMB monthly (target 30–50 ppm)','Use ONLY biguanide-compatible products','NEVER add chlorine','Shock monthly with biguanide oxidizer'],
    },
}

CHEM_TARGETS = [
    ('pH','7.2 – 7.6','7.4','Most critical. Controls all other chemistry and protects surfaces.'),
    ('Free Chlorine','1.0 – 3.0 ppm','2.0 ppm','Primary sanitizer. Test 2–3x per week.'),
    ('Total Alkalinity','80 – 120 ppm','100 ppm','pH buffer. Always adjust before adjusting pH.'),
    ('Calcium Hardness','200 – 400 ppm','300 ppm','Low: etches surfaces. High: causes scale.'),
    ('Cyanuric Acid (CYA)','30 – 50 ppm','40 ppm','Protects chlorine from UV. Max 80 ppm.'),
    ('Salt (SWG only)','2,700 – 3,400 ppm','3,200 ppm','Required for salt cell to generate chlorine.'),
    ('Total Dissolved Solids','< 2,000 ppm','< 1,500 ppm','High TDS reduces chemical effectiveness.'),
]

EQUIP_HOW_TO = {
    'Pump': 'To operate your pump, check that all valves are in the correct position before starting. Prime the pump by ensuring the strainer basket is full of water. Check the pressure gauge on your filter — normal operating pressure is noted on your filter label. Empty the strainer basket weekly.',
    'Filter': 'Check your filter pressure gauge weekly. Clean or backwash when pressure rises 8–10 PSI above your clean starting pressure. For cartridge filters, remove and rinse cartridges. For DE filters, backwash and recharge with fresh DE powder. For sand filters, backwash until water runs clear.',
    'Chlorinator / Salt Cell': 'Your salt cell converts dissolved salt into chlorine automatically. Check the display for any error codes or low salt warnings. Inspect the cell plates every 3 months for scale buildup — clean with a mild acid solution if needed. Do not run the cell if salt levels are below the minimum.',
    'Heater': 'Set your desired temperature on the control panel. Allow 30–60 minutes to heat the pool. Do not run the heater if water flow is restricted — always ensure the pump is running first. Have the heater inspected annually by a licensed technician.',
    'Heat Pump': 'Your heat pump pulls heat from the air to warm the water — it works most efficiently above 50°F air temperature. Set your desired temperature and allow several hours to reach it. Keep the area around the unit clear of debris for proper airflow.',
    'Solar Heater': 'Your solar heater uses roof-mounted panels to warm pool water. The system typically runs automatically when the pool temperature is below the solar panel temperature. Check the diverter valve seasonally to ensure proper flow through the panels.',
    'Chiller': 'Your pool chiller cools the water during hot months. Set your desired temperature on the control panel. The chiller requires adequate water flow — ensure your pump is running at the correct speed.',
    'UV System': 'Your UV system requires no daily operation. Replace the UV bulb annually and clean the quartz sleeve every 3 months. The system indicator light should be on whenever the pump is running.',
    'Ozonator': 'Your ozone system generates ozone to oxidize contaminants. It operates automatically when the pump runs. Check the injector and tubing annually for blockages or cracks.',
    'Automation System': 'Your automation system controls your pool equipment from a single panel or app. Use the display or app to set pump schedules, control lights, adjust temperature, and switch between pool and spa modes. Refer to your manufacturer app for remote access setup.',
    'Timer': 'Your timer controls when your pump runs. Set the ON and OFF trippers to your desired run times — typically 8–12 hours per day in summer, 6–8 hours in cooler months. Check that the clock is set to the correct time after any power outage.',
    'Chemical Controller': 'Your chemical controller monitors pH and ORP continuously and doses chemicals automatically. Check the probes monthly for fouling and calibrate every 3 months. Keep chemical supply tanks filled.',
    'Lights / LED': 'Your LED pool lights are controlled through your automation system or a dedicated switch. To change colors or modes, use your controller or the switch sequence described in your owner\'s manual. LED lights rarely need replacement but can be serviced by a pool technician.',
    'Water Feature / Spillway': 'Your water feature is controlled through your automation system or a dedicated valve. Ensure the water feature valve is open before activating. Inspect the plumbing connections seasonally for leaks.',
    'Cleaner / Vacuum': 'Your robotic/automatic cleaner keeps the pool floor and walls free of debris. Run it 2–4 times per week, or as needed. After each use, remove the cleaner from the pool, empty the filter bag or canister, and store it out of direct sunlight.',
    'Valve': 'Valves control water flow through your pool system. Never close all suction valves while the pump is running. Rotate valves periodically to prevent them from seizing. Label positions are shown in the Valves section of this workbook.',
    'Other': 'Refer to your owner\'s manual for operating instructions specific to this equipment.',
}

SEASONAL_INFO = {
    'opening': [
        ('Remove & store cover', 'Clean and dry your pool cover before storing. Inspect it for damage.'),
        ('Inspect equipment', 'Check pump, filter, and all equipment for winter damage before starting.'),
        ('Reinstall equipment', 'Reconnect any equipment that was winterized and removed.'),
        ('Fill to proper level', 'Water level should be at the middle of the skimmer opening.'),
        ('Start circulation', 'Prime the pump and start the system. Check for leaks at all connections.'),
        ('Balance chemistry', 'Test and adjust pH, alkalinity, and calcium hardness before adding chlorine.'),
        ('Shock the pool', 'Shock with a double dose to oxidize any contaminants from winter.'),
        ('Run filter 24hrs', 'Run the filter continuously for 24–48 hours after opening.'),
    ],
    'closing': [
        ('Balance chemistry', 'Balance pH, alkalinity, and calcium hardness one week before closing.'),
        ('Final shock treatment', 'Shock the pool and allow chlorine to return to normal levels.'),
        ('Clean thoroughly', 'Brush walls, vacuum floor, and clean waterline tile.'),
        ('Lower water level', 'Lower water 12–18 inches below the skimmer (varies by region).'),
        ('Blow out lines', 'Have a technician blow out and plug all plumbing lines to prevent freeze damage.'),
        ('Winterize equipment', 'Drain pump, filter, heater, and all equipment. Add antifreeze if needed.'),
        ('Add winter chemicals', 'Add a winterizing chemical kit to prevent algae growth over the winter.'),
        ('Install cover', 'Install a safety or winter cover securely.'),
    ],
}

TROUBLESHOOTING = [
    ('Green or cloudy water', 'Test and balance chemistry first. Shock with a heavy dose of chlorine. Run filter 24hrs. Brush walls. If algae persists, use an algaecide and vacuum to waste.'),
    ('Pool not clearing after shock', 'Check that your filter is clean and running. Verify your pH is between 7.2–7.6 — high pH prevents chlorine from working. Retest after 24 hours.'),
    ('Pump not priming', 'Check that the strainer basket lid is tight and sealed. Fill the basket with water before starting. Check that suction valves are open. Inspect for air leaks on suction side.'),
    ('Low filter pressure', 'Check that pump strainer basket is not clogged. Verify all suction valves are fully open. Inspect impeller for blockage.'),
    ('High filter pressure', 'Time to clean or backwash your filter. Pressure 8–10 PSI above normal startup means the filter is dirty.'),
    ('Pump making noise', 'A grinding noise may indicate bearing failure. A cavitation sound (sucking air) means a suction-side air leak. Contact your pool technician.'),
    ('Salt cell not producing chlorine', 'Check salt level first — most common cause. Inspect cell for scale. Check for error codes on the display. Verify water temperature is above 60°F.'),
    ('Heater not heating', 'Ensure water flow is adequate — heaters require minimum flow to operate. Check for error codes. Verify gas supply (for gas heaters). Call a technician for persistent issues.'),
    ('Water level dropping', 'A small drop is normal from splash-out and evaporation. More than 1 inch per day suggests a leak. Do a bucket test to confirm: fill a bucket, place it on a step, mark the water line — compare pool drop vs. bucket drop after 24 hours.'),
    ('Foamy water', 'Often caused by algaecides, soaps, or body lotions. Shock the pool and run the filter. Avoid algaecides with high surfactant content.'),
]

def wrap_text(c, text, font, size, max_w):
    words = str(text).split()
    lines, cur = [], []
    for w in words:
        cur.append(w)
        if c.stringWidth(' '.join(cur), font, size) > max_w:
            if len(cur)>1: lines.append(' '.join(cur[:-1])); cur=[w]
            else: lines.append(' '.join(cur)); cur=[]
    if cur: lines.append(' '.join(cur))
    return lines

def get_logo_reader():
    logo_path = os.path.join(os.path.dirname(__file__), 'gw_logo.png')
    if os.path.exists(logo_path):
        return ImageReader(logo_path)
    return None

def draw_hdr_ftr(c, name, page_num):
    c.setFillColor(NAVY); c.rect(0,H-0.55*inch,W,0.55*inch,fill=1,stroke=0)
    c.setFillColor(CYAN); c.rect(0,H-0.57*inch,W,3,fill=1,stroke=0)
    logo = get_logo_reader()
    if logo:
        c.drawImage(logo,0.35*inch,H-0.48*inch,1.4*inch,0.34*inch,mask='auto',preserveAspectRatio=True)
    else:
        c.setFillColor(CYAN); c.setFont('Helvetica-Bold',9); c.drawString(0.4*inch,H-0.35*inch,'GLISTENING WATER')
        c.setFillColor(colors.HexColor('#4A7A9A')); c.setFont('Helvetica',8); c.drawString(0.4*inch+105,H-0.35*inch,'Pool Services')
    c.setFillColor(colors.HexColor('#A0C4D8')); c.setFont('Helvetica',8.5)
    c.drawString(1.9*inch,H-0.35*inch,'Pool School')
    c.setFillColor(colors.HexColor('#4A7A9A')); c.setFont('Helvetica',8.5)
    c.drawRightString(W-0.4*inch,H-0.35*inch,name)
    c.setFillColor(LTGRAY); c.rect(0,0,W,0.42*inch,fill=1,stroke=0)
    c.setFillColor(CYAN); c.rect(0,0.40*inch,W,2,fill=1,stroke=0)
    c.setFillColor(DKGRAY); c.setFont('Helvetica',8); c.drawString(0.5*inch,0.14*inch,'Glistening Water Pool Services  ·  Pool School Workbook')
    c.setFillColor(NAVY); c.setFont('Helvetica-Bold',9); c.drawRightString(W-0.5*inch,0.14*inch,f'Page {page_num}')

def draw_cover(c, student, pool):
    today = datetime.date.today().strftime('%B %d, %Y')
    c.setFillColor(NAVY); c.rect(0,0,W,H,fill=1,stroke=0)
    c.setFillColor(colors.HexColor('#0D2336')); c.rect(W-2.6*inch,0,2.6*inch,H,fill=1,stroke=0)
    c.setFillColor(CYAN); c.rect(0,H-5,W,5,fill=1,stroke=0)
    # Water ripple decorations
    c.setStrokeColor(colors.HexColor('#0F3050')); c.setLineWidth(1.5)
    for i in range(6):
        y = 2.5*inch + (i-3)*0.5*inch
        c.bezier(W-2.5*inch,y, W-2.0*inch,y+0.2*inch, W-1.4*inch,y-0.2*inch, W-0.2*inch,y)
    # Logo
    logo = get_logo_reader()
    if logo:
        c.drawImage(logo,0.55*inch,H-1.3*inch,2.2*inch,0.55*inch,mask='auto',preserveAspectRatio=True)
    else:
        c.setFillColor(CYAN); c.setFont('Helvetica-Bold',16); c.drawString(0.55*inch,H-1.1*inch,'GLISTENING WATER')
        c.setFillColor(WHITE); c.setFont('Helvetica',11); c.drawString(0.55*inch,H-1.35*inch,'Pool Services')
    # Divider
    c.setStrokeColor(CYAN); c.setLineWidth(1.5); c.line(0.55*inch,H-1.55*inch,W-2.8*inch,H-1.55*inch)
    # Title
    c.setFillColor(CYAN); c.setFont('Helvetica',10); c.drawString(0.55*inch,H-1.9*inch,'P O O L   S C H O O L')
    c.setFillColor(WHITE); c.setFont('Helvetica-Bold',30); c.drawString(0.55*inch,H-2.7*inch,'Your Pool')
    c.setFillColor(CYAN); c.setFont('Helvetica-Bold',30); c.drawString(0.55*inch,H-3.2*inch,'Workbook')
    # Student name
    name = student.get('name','')
    c.setFillColor(colors.HexColor('#A0C4D8')); c.setFont('Helvetica',12)
    c.drawString(0.55*inch,H-3.65*inch,'Prepared for:')
    c.setFillColor(WHITE); c.setFont('Helvetica-Bold',16)
    fs = 16 if c.stringWidth(name,'Helvetica-Bold',16)<=4.0*inch else 12
    c.setFont('Helvetica-Bold',fs); c.drawString(0.55*inch,H-3.95*inch,name)
    c.setFillColor(colors.HexColor('#4A7A9A')); c.setFont('Helvetica',10)
    c.drawString(0.55*inch,H-4.2*inch,student.get('address',''))
    # Pool stats
    c.setStrokeColor(colors.HexColor('#1A3A55')); c.setLineWidth(0.75)
    c.line(0.55*inch,H-4.45*inch,W-2.8*inch,H-4.45*inch)
    stats=[]
    if pool.get('gallons'): stats.append((f"{int(pool['gallons']):,}",'GALLONS'))
    if pool.get('shape'): stats.append((pool['shape'],'SHAPE'))
    if pool.get('sanitizer'): stats.append((pool['sanitizer'],'SANITIZER'))
    if pool.get('surface'): stats.append((pool['surface'],'SURFACE'))
    sx=0.55*inch; sw=(W-3.3*inch)/max(len(stats),1) if stats else 1
    for val,lbl in stats:
        c.setFillColor(CYAN); c.setFont('Helvetica-Bold',15); c.drawString(sx,H-4.9*inch,str(val))
        c.setFillColor(DKGRAY); c.setFont('Helvetica',8); c.drawString(sx,H-5.1*inch,lbl); sx+=sw
    # Right panel
    c.setFillColor(CYAN); c.setFont('Helvetica-Bold',10); c.drawCentredString(W-1.3*inch,H-1.2*inch,'POOL SCHOOL')
    c.setFillColor(DKGRAY); c.setFont('Helvetica',8); c.drawCentredString(W-1.3*inch,H-1.42*inch,'WORKBOOK')
    badges = []
    if pool.get('type'): badges.append((pool['type'],BLUE))
    if pool.get('surface'): badges.append((pool['surface'],TEAL))
    if pool.get('spa')=='yes': badges.append(('+ SPA',GREEN))
    by = H-2.0*inch
    for txt,col in badges:
        c.setFillColor(col); c.roundRect(W-2.2*inch,by,1.8*inch,0.38*inch,4,fill=1,stroke=0)
        c.setFillColor(WHITE); c.setFont('Helvetica-Bold',9); c.drawCentredString(W-1.3*inch,by+0.12*inch,txt.upper())
        by -= 0.52*inch
    # Footer band
    c.setFillColor(colors.HexColor('#0D2336')); c.rect(0,0.9*inch,W-2.6*inch,0.7*inch,fill=1,stroke=0)
    c.setFillColor(colors.HexColor('#4A7A9A')); c.setFont('Helvetica',7); c.drawString(0.55*inch,1.45*inch,'LESSON DATE')
    c.setFillColor(WHITE); c.setFont('Helvetica-Bold',11); c.drawString(0.55*inch,1.18*inch,today)
    c.setFillColor(CYAN); c.rect(0,0,W,0.88*inch,fill=1,stroke=0)
    c.setFillColor(NAVY); c.setFont('Helvetica-Bold',9); c.drawString(0.4*inch,0.14*inch,'Glistening Water Pool Services  ·  Pool School')
    c.setFont('Helvetica',8); c.drawRightString(W-0.4*inch,0.14*inch,'glisteningwaterpoolservices.com')

def build_workbook(student, pool, equipment, valves_data, photo_map):
    san_type = pool.get('sanitizer','Chlorine')
    san_info = SANITIZER_INFO.get(san_type, SANITIZER_INFO['Chlorine'])
    name = student.get('name','Student')
    today = datetime.date.today().strftime('%B %d, %Y')
    buf = io.BytesIO()
    c = rl_canvas.Canvas(buf, pagesize=letter)
    c.setTitle(f"Pool School Workbook — {name}")

    # Cover
    draw_cover(c, student, pool)
    c.showPage()

    ML=0.55*inch; MT=0.72*inch; MB=0.62*inch; AW=W-2*ML
    cur_y=[H-MT]; page_num=[2]
    draw_hdr_ftr(c,name,2)

    def new_page():
        c.showPage(); page_num[0]+=1; draw_hdr_ftr(c,name,page_num[0]); cur_y[0]=H-MT
    def need(h): return cur_y[0]-h < MB
    def adv(h): cur_y[0]-=h

    def chapter(title, subtitle='', color=CYAN):
        new_page()
        # Full-width chapter banner
        c.setFillColor(NAVY); c.rect(0,H-MT-0.85*inch,W,0.85*inch,fill=1,stroke=0)
        c.setFillColor(CYAN); c.rect(0,H-MT-0.87*inch,W,3,fill=1,stroke=0)
        c.setFillColor(color); c.setFont('Helvetica-Bold',18)
        c.drawString(ML,H-MT-0.58*inch,title)
        if subtitle:
            c.setFillColor(colors.HexColor('#A0C4D8')); c.setFont('Helvetica',10)
            c.drawString(ML,H-MT-0.78*inch,subtitle)
        cur_y[0]=H-MT-0.95*inch
        adv(14)

    def sec(text, color=CYAN):
        adv(6)
        if need(32): new_page()
        c.setFillColor(LTGRAY); c.rect(ML,cur_y[0]-26,AW,26,fill=1,stroke=0)
        c.setFillColor(color); c.rect(ML,cur_y[0]-26,5,26,fill=1,stroke=0)
        c.setFillColor(NAVY); c.setFont('Helvetica-Bold',11); c.drawString(ML+14,cur_y[0]-18,text)
        adv(34)

    def body(text, font='Helvetica', size=10, color=TEXT, indent=0):
        lines = wrap_text(c, text, font, size, AW-indent-10)
        for ln in lines:
            if need(size+6): new_page()
            c.setFillColor(color); c.setFont(font,size)
            c.drawString(ML+indent, cur_y[0]-size, ln)
            adv(size+5)
        adv(4)

    def bullet(text, color=TEXT):
        lines = wrap_text(c, text, 'Helvetica', 9.5, AW-22)
        for i,ln in enumerate(lines):
            if need(16): new_page()
            if i==0:
                c.setFillColor(CYAN); c.circle(ML+7,cur_y[0]-6,2.5,fill=1,stroke=0)
                c.setFillColor(color); c.setFont('Helvetica',9.5); c.drawString(ML+16,cur_y[0]-9,ln)
            else:
                c.setFillColor(color); c.setFont('Helvetica',9.5); c.drawString(ML+16,cur_y[0]-9,ln)
            adv(15)

    def info_box(label, text, bg=LTBLUE, border=BLUE):
        lines=wrap_text(c,text,'Helvetica',9.5,AW-50)
        bh=len(lines)*14+28
        if need(bh+4): new_page()
        y=cur_y[0]-bh
        c.setFillColor(bg); c.roundRect(ML,y,AW,bh,5,fill=1,stroke=0)
        c.setStrokeColor(border); c.setLineWidth(0.75); c.roundRect(ML,y,AW,bh,5,fill=0,stroke=1)
        c.setFillColor(border); c.setFont('Helvetica-Bold',8); c.drawString(ML+10,y+bh-16,label.upper())
        c.setFillColor(TEXT); c.setFont('Helvetica',9.5)
        for i,ln in enumerate(lines): c.drawString(ML+10,y+bh-30-i*14,ln)
        adv(bh+8)

    def photo_strip(photos, caption=''):
        if not photos: return
        PSIZ=1.1*inch; gap=6
        total_w=len(photos)*(PSIZ+gap)-gap
        ph2=PSIZ+24
        if need(ph2+8): new_page()
        px=ML; py=cur_y[0]-ph2
        for ph in photos[:4]:
            try:
                ir=ImageReader(io.BytesIO(bytes(ph['data']))); iw,ih=ir.getSize()
                sc=min(PSIZ/iw,PSIZ/ih); dw,dh=iw*sc,ih*sc
                c.setFillColor(LTGRAY); c.roundRect(px,py+20,PSIZ,PSIZ,4,fill=1,stroke=0)
                c.drawImage(ir,px+(PSIZ-dw)/2,py+20+(PSIZ-dh)/2,dw,dh,mask='auto')
                c.setStrokeColor(MIDGRAY); c.setLineWidth(0.5); c.roundRect(px,py+20,PSIZ,PSIZ,4,fill=0,stroke=1)
                if ph.get('caption'):
                    c.setFillColor(DKGRAY); c.setFont('Helvetica',7.5)
                    cap=ph['caption'][:22]
                    c.drawCentredString(px+PSIZ/2,py+10,cap)
            except: pass
            px+=PSIZ+gap
        adv(ph2+6)

    def equip_header(eq):
        bm=' '.join(filter(None,[eq.get('brand'),eq.get('model')]))
        yr=f" ({eq['year']})" if eq.get('year') else ''
        cond=eq.get('condition','na')
        bbg={'good':LTGREEN,'fair':LTAMBER,'poor':LTRED}.get(cond,LTBLUE)
        bfg={'good':GREEN,'fair':AMBER,'poor':RED}.get(cond,BLUE)
        blbl={'good':'Good','fair':'Fair','poor':'Needs Service','na':'Unknown'}.get(cond,'Unknown')
        if need(52): new_page()
        c.setFillColor(LTBLUE); c.rect(ML,cur_y[0]-46,AW,46,fill=1,stroke=0)
        c.setStrokeColor(BLUE); c.setLineWidth(1); c.rect(ML,cur_y[0]-46,AW,46,fill=0,stroke=1)
        c.setFillColor(BLUE); c.rect(ML,cur_y[0]-46,6,46,fill=1,stroke=0)
        c.setFillColor(NAVY); c.setFont('Helvetica-Bold',12); c.drawString(ML+14,cur_y[0]-18,eq.get('type','Equipment'))
        c.setFillColor(DKGRAY); c.setFont('Helvetica',9.5); c.drawString(ML+14,cur_y[0]-32,bm+yr)
        if eq.get('serial'): c.setFont('Helvetica',8.5); c.drawString(ML+14,cur_y[0]-43,f"S/N: {eq['serial']}")
        bw=1.0*inch; bhh=22; bx=ML+AW-bw-8; by2=cur_y[0]-34
        c.setFillColor(bbg); c.roundRect(bx,by2,bw,bhh,4,fill=1,stroke=0)
        c.setFillColor(bfg); c.setFont('Helvetica-Bold',8.5); c.drawCentredString(bx+bw/2,by2+6,blbl)
        adv(54)

    # ─────────────────────────────────────────
    # CHAPTER 1 — YOUR POOL
    # ─────────────────────────────────────────
    chapter('Your Pool', 'Pool specifications and overview')
    sec('POOL SPECIFICATIONS')
    specs=[('Shape',pool.get('shape')),('Type',pool.get('type')),('Surface',pool.get('surface')),
           ('Sanitizer',pool.get('sanitizer')),('Volume',f"{int(pool['gallons']):,} gallons" if pool.get('gallons') else None),
           ('Deep End',f"{pool['depth']} ft" if pool.get('depth') else None),
           ('Spa / Hot Tub','Yes' if pool.get('spa')=='yes' else 'No' if pool.get('spa')=='no' else None),
           ('Year Built',str(pool['year_built']) if pool.get('year_built') else None)]
    CW=(AW-8)/2; CH=40
    pairs=[(l,v) for l,v in specs if v]
    nrows=(len(pairs)+1)//2
    if need(nrows*(CH+4)+8): new_page()
    for i,(lbl,val) in enumerate(pairs):
        col=i%2; row=i//2
        cx=ML+col*(CW+8); cy=cur_y[0]-row*(CH+4)-CH
        c.setFillColor(LTGRAY); c.rect(cx,cy,CW,CH,fill=1,stroke=0)
        c.setStrokeColor(MIDGRAY); c.setLineWidth(0.5); c.rect(cx,cy,CW,CH,fill=0,stroke=1)
        c.setFillColor(CYAN); c.rect(cx,cy,3,CH,fill=1,stroke=0)
        c.setFillColor(DKGRAY); c.setFont('Helvetica',7.5); c.drawString(cx+9,cy+CH-13,lbl.upper())
        c.setFillColor(TEXT); c.setFont('Helvetica-Bold',10.5); c.drawString(cx+9,cy+9,str(val))
    adv(nrows*(CH+4)+10)
    if pool.get('notes'):
        info_box('About This Pool', pool['notes'])
    # Pool photo
    pool_photos = photo_map.get(('pool', pool.get('id')), [])
    if pool_photos:
        sec('POOL PHOTO')
        photo_strip(pool_photos)

    # ─────────────────────────────────────────
    # CHAPTER 2 — VALVES
    # ─────────────────────────────────────────
    if valves_data:
        chapter('Valves', 'Your valve locations, labels, and positions')
        body('Valves control the flow of water through your pool system. Never close all suction valves while the pump is running. The valves below are specific to your installation.', color=DKGRAY)
        adv(6)
        for vi, valve in enumerate(valves_data):
            if need(80): new_page()
            vh=max(70, 50+(1 if valve.get('position_notes') else 0)*14)
            vy=cur_y[0]-vh
            c.setFillColor(WHITE); c.roundRect(ML,vy,AW,vh,5,fill=1,stroke=0)
            c.setStrokeColor(MIDGRAY); c.setLineWidth(0.5); c.roundRect(ML,vy,AW,vh,5,fill=0,stroke=1)
            c.setFillColor(CYAN); c.roundRect(ML,vy,5,vh,5,fill=1,stroke=0)
            c.setFillColor(NAVY); c.setFont('Helvetica-Bold',11); c.drawString(ML+14,vy+vh-18,valve.get('label','Valve'))
            if valve.get('location'): c.setFillColor(DKGRAY); c.setFont('Helvetica',9); c.drawString(ML+14,vy+vh-31,valve['location'])
            # Open/closed positions
            ox=ML+14; oy=vy+vh-50
            if valve.get('position_open'):
                c.setFillColor(LTGREEN); c.roundRect(ox,oy,1.8*inch,18,3,fill=1,stroke=0)
                c.setFillColor(GREEN); c.setFont('Helvetica-Bold',7.5); c.drawString(ox+5,oy+5.5,'OPEN:')
                c.setFillColor(TEXT); c.setFont('Helvetica',8.5); c.drawString(ox+38,oy+5.5,valve['position_open'][:30])
                ox+=1.9*inch
            if valve.get('position_closed'):
                c.setFillColor(LTRED); c.roundRect(ox,oy,1.8*inch,18,3,fill=1,stroke=0)
                c.setFillColor(RED); c.setFont('Helvetica-Bold',7.5); c.drawString(ox+5,oy+5.5,'CLOSED:')
                c.setFillColor(TEXT); c.setFont('Helvetica',8.5); c.drawString(ox+45,oy+5.5,valve['position_closed'][:28])
            if valve.get('position_notes'):
                c.setFillColor(DKGRAY); c.setFont('Helvetica-Oblique',8.5); c.drawString(ML+14,vy+9,valve['position_notes'][:80])
            adv(vh+6)
            # Valve photos
            vp=photo_map.get(('valve',valve['id']),[])
            if vp: photo_strip(vp)

    # ─────────────────────────────────────────
    # CHAPTERS 3+ — EQUIPMENT (in order)
    # ─────────────────────────────────────────
    CATEGORY_ORDER = ['Pump','Filter','Chlorinator / Salt Cell','UV System','Ozonator',
                      'Heater','Heat Pump','Solar Heater','Chiller',
                      'Lights / LED','Cleaner / Vacuum','Automation System',
                      'Timer','Chemical Controller','Water Feature / Spillway','Valve','Other']
    CATEGORY_CHAPTERS = {
        'Pump': ('Pump','How water moves through your system'),
        'Filter': ('Filter','Keeping your water clean and clear'),
        'Chlorinator / Salt Cell': ('Sanitizer','Your water sanitization system'),
        'UV System': ('UV System','Ultraviolet sanitization'),
        'Ozonator': ('Ozonator','Ozone sanitization system'),
        'Heater': ('Heater','Heating your pool water'),
        'Heat Pump': ('Heat Pump','Efficient pool heating'),
        'Solar Heater': ('Solar Heater','Solar pool heating'),
        'Chiller': ('Chiller','Cooling your pool water'),
        'Lights / LED': ('Pool Lights','Lighting your pool'),
        'Cleaner / Vacuum': ('Pool Cleaner','Automatic cleaning system'),
        'Automation System': ('Automation','Controlling your pool system'),
        'Timer': ('Timer','Scheduling your equipment'),
        'Chemical Controller': ('Chemical Controller','Automated water chemistry'),
        'Water Feature / Spillway': ('Water Features','Decorative water elements'),
        'Valve': ('Valves','Additional valve equipment'),
        'Other': ('Additional Equipment','Other pool equipment'),
    }
    seen_types = set()
    for eq_type in CATEGORY_ORDER:
        type_equip = [e for e in equipment if e.get('type')==eq_type]
        if not type_equip: continue
        ch_title, ch_sub = CATEGORY_CHAPTERS.get(eq_type,(eq_type,''))
        chapter(ch_title, ch_sub)
        for eq in type_equip:
            equip_header(eq)
            eq_photos=photo_map.get(('equipment',eq['id']),[])
            if eq_photos:
                photo_strip(eq_photos)
            how_to = eq.get('how_to') or EQUIP_HOW_TO.get(eq_type,'')
            if how_to:
                sec('HOW TO OPERATE', BLUE)
                body(how_to, color=TEXT)
            if eq.get('notes'):
                info_box('Notes About Your ' + eq_type, eq['notes'])
            adv(6)

    # ─────────────────────────────────────────
    # WATER CHEMISTRY
    # ─────────────────────────────────────────
    chapter('Water Chemistry', f'Targets for your {san_type} pool')
    # Sanitizer hero box
    bh=90
    if need(bh+8): new_page()
    y=cur_y[0]-bh
    c.setFillColor(NAVY2); c.rect(ML,y,AW,bh,fill=1,stroke=0)
    c.setStrokeColor(CYAN); c.setLineWidth(2); c.rect(ML,y,AW,bh,fill=0,stroke=1)
    c.setFillColor(CYAN); c.setFont('Helvetica-Bold',12); c.drawString(ML+14,y+bh-20,san_info['headline'])
    c.setFillColor(colors.HexColor('#A0C4D8')); c.setFont('Helvetica',9.5)
    for i,ln in enumerate(wrap_text(c,san_info['desc'],'Helvetica',9.5,AW-30)[:4]):
        c.drawString(ML+14,y+bh-36-i*13,ln)
    adv(bh+12)
    # Chemistry table
    sec('TARGET CHEMISTRY LEVELS')
    cws=[1.5*inch,1.2*inch,0.85*inch,AW-3.55*inch]
    if need(24): new_page()
    y=cur_y[0]-24; c.setFillColor(NAVY); c.rect(ML,y,AW,24,fill=1,stroke=0)
    c.setFillColor(WHITE); c.setFont('Helvetica-Bold',9); cx=ML
    for hdr,cw in zip(['Parameter','Target Range','Ideal','Notes'],cws):
        c.drawString(cx+7,y+7,hdr); cx+=cw
    adv(24)
    for ri,(param,rng,ideal,note) in enumerate([r for r in CHEM_TARGETS if not (r[0]=='Salt (SWG only)' and san_type!='Salt / SWG')]):
        if need(38): new_page()
        y=cur_y[0]-38; hl=param=='Salt (SWG only)' and san_type=='Salt / SWG'
        c.setFillColor(colors.HexColor('#E8F4FD') if hl else (WHITE if ri%2==0 else LTGRAY))
        c.rect(ML,y,AW,38,fill=1,stroke=0)
        c.setStrokeColor(MIDGRAY); c.setLineWidth(0.5); c.line(ML,y,ML+AW,y)
        c.setFillColor(BLUE if hl else TEXT); c.setFont('Helvetica-Bold',9.5); c.drawString(ML+7,y+25,param)
        c.setFillColor(DKGRAY); c.setFont('Helvetica',7.5); c.drawString(ML+7,y+8,note[:55]+('...' if len(note)>55 else ''))
        x2=ML+cws[0]; c.setFillColor(NAVY); c.setFont('Helvetica-Bold',9.5); c.drawString(x2+7,y+18,rng)
        x3=x2+cws[1]; c.setFillColor(DKGRAY); c.setFont('Helvetica',9); c.drawString(x3+7,y+18,ideal)
        for xi in [cws[0],cws[0]+cws[1],cws[0]+cws[1]+cws[2]]:
            c.setStrokeColor(MIDGRAY); c.line(ML+xi,y,ML+xi,y+38)
        adv(38)
    adv(10)
    info_box('PRO TIP', 'Always adjust Total Alkalinity before adjusting pH. Alkalinity stabilizes pH — getting it right first prevents "pH bounce" and saves you time and chemicals.')

    # ─────────────────────────────────────────
    # DOSING CALCULATOR
    # ─────────────────────────────────────────
    chapter('Dosing Calculator', f'Chemical doses for your {pool.get("gallons",0) and int(pool["gallons"]):,}-gallon pool' if pool.get('gallons') else 'Chemical doses for your pool')
    gallons = pool.get('gallons') or 0
    body('Use this chart to know exactly how much of each chemical to add to your specific pool. These amounts are calculated for your pool volume.', color=DKGRAY)
    adv(8)
    if gallons:
        doses = [
            ('Raise pH 0.2','Soda Ash (Sodium Carbonate)',f"{gallons/10000*6:.0f} oz  ({gallons/10000*6/16:.1f} lbs)"),
            ('Lower pH 0.2','Dry Acid (Sodium Bisulfate)',f"{gallons/10000*10:.0f} oz  ({gallons/10000*10/16:.1f} lbs)"),
            ('Raise Alkalinity 10 ppm','Baking Soda (Sodium Bicarbonate)',f"{gallons/10000*1.4:.1f} lbs"),
            ('Lower Alkalinity 10 ppm','Muriatic Acid',f"{gallons/10000*26:.0f} oz"),
            ('Raise Calcium 10 ppm','Calcium Chloride',f"{gallons/10000*1.25:.1f} lbs"),
            ('Raise CYA 10 ppm','Cyanuric Acid (Stabilizer)',f"{gallons/10000*1.3:.1f} lbs"),
            ('Shock (1 bag per 10k gal)','Cal-Hypo or Di-Chlor Shock',f"{gallons/10000:.1f} lbs  ({max(1,round(gallons/10000)):.0f} bag{'s' if gallons>10000 else ''})"),
            ('Add Algaecide','60% Algaecide',f"{gallons/10000*4:.0f} oz"),
        ]
        if san_type=='Salt / SWG':
            doses.append(('Raise Salt 100 ppm','Pool Salt (NaCl)',f"{gallons/10000*8.3:.0f} lbs"))
        if need(len(doses)*32+30): new_page()
        y=cur_y[0]-26; c.setFillColor(NAVY); c.rect(ML,y,AW,26,fill=1,stroke=0)
        c.setFillColor(WHITE); c.setFont('Helvetica-Bold',9)
        c.drawString(ML+8,y+8,'Goal'); c.drawString(ML+AW*0.38,y+8,'Chemical')
        c.drawRightString(ML+AW-8,y+8,'Amount to Add')
        adv(26)
        for ri,(goal,chem,amt) in enumerate(doses):
            if need(30): new_page()
            y=cur_y[0]-30
            c.setFillColor(WHITE if ri%2==0 else LTGRAY); c.rect(ML,y,AW,30,fill=1,stroke=0)
            c.setStrokeColor(MIDGRAY); c.setLineWidth(0.4); c.line(ML,y,ML+AW,y)
            c.setFillColor(TEXT); c.setFont('Helvetica-Bold',9); c.drawString(ML+8,y+10,goal)
            c.setFillColor(DKGRAY); c.setFont('Helvetica',8.5); c.drawString(ML+AW*0.38,y+10,chem)
            c.setFillColor(BLUE); c.setFont('Helvetica-Bold',9.5); c.drawRightString(ML+AW-8,y+10,amt)
            adv(30)
        adv(8)
        info_box('IMPORTANT', 'Always add chemicals to water — never add water to chemicals. Add one chemical at a time with the pump running. Wait at least 15 minutes between adding different chemicals. Never mix chemicals together.')
    else:
        info_box('NOTE', 'Pool volume not entered. Add your pool\'s gallon count in the Pool Specifications section to see personalized dosing amounts.')

    # ─────────────────────────────────────────
    # SEASONAL — OPENING
    # ─────────────────────────────────────────
    chapter('Opening Your Pool', 'Spring startup checklist')
    body('Follow these steps each spring to open your pool safely and get the water balanced quickly.', color=DKGRAY)
    adv(8)
    for i,(step,desc) in enumerate(SEASONAL_INFO['opening']):
        if need(48): new_page()
        y=cur_y[0]-44
        c.setFillColor(WHITE); c.roundRect(ML,y,AW,44,5,fill=1,stroke=0)
        c.setStrokeColor(MIDGRAY); c.setLineWidth(0.5); c.roundRect(ML,y,AW,44,5,fill=0,stroke=1)
        # Step number circle
        c.setFillColor(CYAN); c.circle(ML+18,y+22,13,fill=1,stroke=0)
        c.setFillColor(NAVY); c.setFont('Helvetica-Bold',11); c.drawCentredString(ML+18,y+17.5,str(i+1))
        # Checkbox
        c.setFillColor(WHITE); c.setStrokeColor(MIDGRAY); c.setLineWidth(1.2)
        c.rect(ML+AW-22,y+14,16,16,fill=1,stroke=1)
        c.setFillColor(TEXT); c.setFont('Helvetica-Bold',10.5); c.drawString(ML+36,y+28,step)
        lines=wrap_text(c,desc,'Helvetica',9,AW-65)
        c.setFillColor(DKGRAY); c.setFont('Helvetica',9)
        for j,ln in enumerate(lines[:2]): c.drawString(ML+36,y+16-j*12,ln)
        adv(50)

    # ─────────────────────────────────────────
    # SEASONAL — CLOSING
    # ─────────────────────────────────────────
    chapter('Closing Your Pool', 'Fall winterization checklist')
    body('Follow these steps each fall to protect your pool and equipment from freeze damage.', color=DKGRAY)
    adv(8)
    for i,(step,desc) in enumerate(SEASONAL_INFO['closing']):
        if need(48): new_page()
        y=cur_y[0]-44
        c.setFillColor(WHITE); c.roundRect(ML,y,AW,44,5,fill=1,stroke=0)
        c.setStrokeColor(MIDGRAY); c.setLineWidth(0.5); c.roundRect(ML,y,AW,44,5,fill=0,stroke=1)
        c.setFillColor(NAVY2); c.circle(ML+18,y+22,13,fill=1,stroke=0)
        c.setFillColor(WHITE); c.setFont('Helvetica-Bold',11); c.drawCentredString(ML+18,y+17.5,str(i+1))
        c.setFillColor(WHITE); c.setStrokeColor(MIDGRAY); c.setLineWidth(1.2)
        c.rect(ML+AW-22,y+14,16,16,fill=1,stroke=1)
        c.setFillColor(TEXT); c.setFont('Helvetica-Bold',10.5); c.drawString(ML+36,y+28,step)
        lines=wrap_text(c,desc,'Helvetica',9,AW-65)
        c.setFillColor(DKGRAY); c.setFont('Helvetica',9)
        for j,ln in enumerate(lines[:2]): c.drawString(ML+36,y+16-j*12,ln)
        adv(50)

    # ─────────────────────────────────────────
    # TROUBLESHOOTING
    # ─────────────────────────────────────────
    chapter('Troubleshooting', 'Common problems and solutions')
    body('Use this guide when something doesn\'t look right with your pool. Most problems have a simple fix.', color=DKGRAY)
    adv(8)
    for ri,(problem,solution) in enumerate(TROUBLESHOOTING):
        sol_lines=wrap_text(c,solution,'Helvetica',9,AW-30)
        th=max(50, len(sol_lines)*13+34)
        if need(th+4): new_page()
        y=cur_y[0]-th
        c.setFillColor(WHITE if ri%2==0 else LTGRAY); c.rect(ML,y,AW,th,fill=1,stroke=0)
        c.setStrokeColor(MIDGRAY); c.setLineWidth(0.5); c.rect(ML,y,AW,th,fill=0,stroke=1)
        c.setFillColor(AMBER); c.rect(ML,y,5,th,fill=1,stroke=0)
        c.setFillColor(TEXT); c.setFont('Helvetica-Bold',10); c.drawString(ML+13,y+th-16,problem)
        c.setFillColor(DKGRAY); c.setFont('Helvetica',9)
        for j,ln in enumerate(sol_lines): c.drawString(ML+13,y+th-30-j*13,ln)
        adv(th+5)

    # ─────────────────────────────────────────
    # THINGS TO REMEMBER
    # ─────────────────────────────────────────
    chapter('Things to Remember', 'Notes from your pool lesson')
    c.setFillColor(DKGRAY); c.setFont('Helvetica-Oblique',9.5)
    c.drawString(ML,cur_y[0]-13,'Use this page to write down anything important from your pool lesson today.')
    adv(26)
    LINE_H=28; LINE_COLOR=colors.HexColor('#C8D8EA'); ALT=colors.HexColor('#F0F5FB')
    count=0
    while cur_y[0]-LINE_H > MB+20:
        if count%2==0:
            c.setFillColor(ALT); c.rect(ML,cur_y[0]-LINE_H,AW,LINE_H,fill=1,stroke=0)
        c.setStrokeColor(LINE_COLOR); c.setLineWidth(0.75)
        c.line(ML+22,cur_y[0]-LINE_H,ML+AW,cur_y[0]-LINE_H)
        c.setFillColor(colors.HexColor('#C8D8EA')); c.setFont('Helvetica',7)
        c.drawString(ML+3,cur_y[0]-LINE_H+9,str(count+1))
        adv(LINE_H); count+=1
    c.setFillColor(DKGRAY); c.setFont('Helvetica-Oblique',8)
    c.drawCentredString(W/2,MB+10,'Thank you for choosing Glistening Water Pool Services.')

    c.save(); buf.seek(0); return buf.read()

# ══════════════════════════════════════════════════════════════════
#  ROUTES — SERVE APP
# ══════════════════════════════════════════════════════════════════

@app.route('/')
def serve_admin():
    with open(os.path.join(os.path.dirname(__file__),'admin.html'),'r') as f: html=f.read()
    return html,200,{'Content-Type':'text/html'}

@app.route('/student/<token>')
def serve_student(token):
    with open(os.path.join(os.path.dirname(__file__),'student.html'),'r') as f: html=f.read()
    return html,200,{'Content-Type':'text/html'}

@app.route('/gw_logo.png')
def serve_logo():
    logo_path = os.path.join(os.path.dirname(__file__),'gw_logo.png')
    if os.path.exists(logo_path):
        return send_file(logo_path, mimetype='image/png')
    return '',404

# ══════════════════════════════════════════════════════════════════
#  ROUTES — STUDENTS (admin)
# ══════════════════════════════════════════════════════════════════

@app.route('/api/students', methods=['GET'])
def list_students():
    db=get_db(); cur=db.cursor()
    cur.execute("""SELECT s.*,p.sanitizer,p.gallons,p.shape,
        COUNT(DISTINCT e.id) as equip_count, COUNT(DISTINCT v.id) as valve_count
        FROM students s
        LEFT JOIN pools p ON p.student_id=s.id
        LEFT JOIN equipment e ON e.student_id=s.id
        LEFT JOIN valves v ON v.student_id=s.id
        GROUP BY s.id,p.sanitizer,p.gallons,p.shape ORDER BY s.name""")
    rows=[dict(r) for r in cur.fetchall()]
    cur.close(); db.close(); return jresp(rows)

@app.route('/api/students', methods=['POST'])
def create_student():
    d=request.json; db=get_db(); cur=db.cursor()
    token=make_token()
    while True:
        cur.execute("SELECT id FROM students WHERE token=%s",[token])
        if not cur.fetchone(): break
        token=make_token()
    cur.execute("""INSERT INTO students(name,address,phone,email,token,notes)
        VALUES(%s,%s,%s,%s,%s,%s) RETURNING id""",
        [d.get('name'),d.get('address'),d.get('phone'),d.get('email'),token,d.get('notes')])
    sid=cur.fetchone()['id']
    cur.execute("INSERT INTO pools(student_id) VALUES(%s)",[sid])
    db.commit()
    result=get_student_full(cur,sid)
    cur.close(); db.close(); return jresp(result,201)

@app.route('/api/students/<int:sid>', methods=['GET'])
def get_student(sid):
    db=get_db(); cur=db.cursor()
    result=get_student_full(cur,sid)
    cur.close(); db.close()
    return jresp(result) if result else (jresp({'error':'Not found'}),404)

@app.route('/api/students/<int:sid>', methods=['PUT'])
def update_student(sid):
    d=request.json; db=get_db(); cur=db.cursor()
    cur.execute("UPDATE students SET name=%s,address=%s,phone=%s,email=%s,notes=%s WHERE id=%s",
        [d.get('name'),d.get('address'),d.get('phone'),d.get('email'),d.get('notes'),sid])
    db.commit(); result=get_student_full(cur,sid)
    cur.close(); db.close(); return jresp(result)

@app.route('/api/students/<int:sid>', methods=['DELETE'])
def delete_student(sid):
    db=get_db(); cur=db.cursor()
    cur.execute("DELETE FROM students WHERE id=%s",[sid])
    db.commit(); cur.close(); db.close(); return jresp({'ok':True})

# ══════════════════════════════════════════════════════════════════
#  ROUTES — TOKEN (student access)
# ══════════════════════════════════════════════════════════════════

@app.route('/api/token/<token>', methods=['GET'])
def get_by_token(token):
    db=get_db(); cur=db.cursor()
    cur.execute("SELECT id FROM students WHERE token=%s",[token])
    row=cur.fetchone()
    if not row: cur.close(); db.close(); return jresp({'error':'Not found'},404)
    result=get_student_full(cur,row['id'])
    cur.close(); db.close(); return jresp(result)

# ══════════════════════════════════════════════════════════════════
#  ROUTES — POOL
# ══════════════════════════════════════════════════════════════════

@app.route('/api/students/<int:sid>/pool', methods=['PUT'])
def update_pool(sid):
    d=request.json; db=get_db(); cur=db.cursor()
    cur.execute("SELECT id FROM pools WHERE student_id=%s",[sid])
    if cur.fetchone():
        cur.execute("""UPDATE pools SET shape=%s,type=%s,surface=%s,sanitizer=%s,gallons=%s,
            depth=%s,spa=%s,year_built=%s,notes=%s WHERE student_id=%s""",
            [d.get('shape'),d.get('type'),d.get('surface'),d.get('sanitizer'),d.get('gallons'),
             d.get('depth'),d.get('spa'),d.get('year_built'),d.get('notes'),sid])
    else:
        cur.execute("""INSERT INTO pools(student_id,shape,type,surface,sanitizer,gallons,depth,spa,year_built,notes)
            VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            [sid,d.get('shape'),d.get('type'),d.get('surface'),d.get('sanitizer'),
             d.get('gallons'),d.get('depth'),d.get('spa'),d.get('year_built'),d.get('notes')])
    db.commit()
    cur.execute("SELECT * FROM pools WHERE student_id=%s",[sid])
    result=dict(cur.fetchone() or {})
    cur.close(); db.close(); return jresp(result)

# ══════════════════════════════════════════════════════════════════
#  ROUTES — EQUIPMENT
# ══════════════════════════════════════════════════════════════════

@app.route('/api/students/<int:sid>/equipment', methods=['POST'])
def create_equipment(sid):
    d=request.json; db=get_db(); cur=db.cursor()
    cur.execute("""INSERT INTO equipment(student_id,category,type,brand,model,serial,year,condition,how_to,notes,sort_order)
        VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
        [sid,d.get('category',d.get('type')),d.get('type'),d.get('brand'),d.get('model'),
         d.get('serial'),d.get('year'),d.get('condition','good'),d.get('how_to'),d.get('notes'),d.get('sort_order',0)])
    eid=cur.fetchone()['id']
    for b64 in d.get('new_photos',[]):
        img=decode_photo(b64)
        if img: cur.execute("INSERT INTO photos(entity_type,entity_id,data,mime_type) VALUES('equipment',%s,%s,'image/jpeg')",[eid,psycopg2.Binary(img)])
    db.commit()
    cur.execute("SELECT * FROM equipment WHERE id=%s",[eid])
    eq=dict(cur.fetchone())
    cur.execute("SELECT id,mime_type,caption FROM photos WHERE entity_type='equipment' AND entity_id=%s",[eid])
    eq['photos']=[dict(r) for r in cur.fetchall()]
    cur.close(); db.close(); return jresp(eq,201)

@app.route('/api/equipment/<int:eid>', methods=['PUT'])
def update_equipment(eid):
    d=request.json; db=get_db(); cur=db.cursor()
    cur.execute("""UPDATE equipment SET type=%s,brand=%s,model=%s,serial=%s,year=%s,
        condition=%s,how_to=%s,notes=%s WHERE id=%s""",
        [d.get('type'),d.get('brand'),d.get('model'),d.get('serial'),d.get('year'),
         d.get('condition'),d.get('how_to'),d.get('notes'),eid])
    for b64 in d.get('new_photos',[]):
        img=decode_photo(b64)
        if img: cur.execute("INSERT INTO photos(entity_type,entity_id,data,mime_type) VALUES('equipment',%s,%s,'image/jpeg')",[eid,psycopg2.Binary(img)])
    for pid in d.get('deleted_photo_ids',[]):
        cur.execute("DELETE FROM photos WHERE id=%s AND entity_type='equipment'",[pid])
    db.commit()
    cur.execute("SELECT * FROM equipment WHERE id=%s",[eid])
    eq=dict(cur.fetchone())
    cur.execute("SELECT id,mime_type,caption FROM photos WHERE entity_type='equipment' AND entity_id=%s",[eid])
    eq['photos']=[dict(r) for r in cur.fetchall()]
    cur.close(); db.close(); return jresp(eq)

@app.route('/api/equipment/<int:eid>', methods=['DELETE'])
def delete_equipment(eid):
    db=get_db(); cur=db.cursor()
    cur.execute("DELETE FROM equipment WHERE id=%s",[eid])
    db.commit(); cur.close(); db.close(); return jresp({'ok':True})

# ══════════════════════════════════════════════════════════════════
#  ROUTES — VALVES
# ══════════════════════════════════════════════════════════════════

@app.route('/api/students/<int:sid>/valves', methods=['POST'])
def create_valve(sid):
    d=request.json; db=get_db(); cur=db.cursor()
    cur.execute("""INSERT INTO valves(student_id,label,location,position_open,position_closed,position_notes,sort_order)
        VALUES(%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
        [sid,d.get('label'),d.get('location'),d.get('position_open'),d.get('position_closed'),d.get('position_notes'),d.get('sort_order',0)])
    vid=cur.fetchone()['id']
    for b64 in d.get('new_photos',[]):
        img=decode_photo(b64)
        if img: cur.execute("INSERT INTO photos(entity_type,entity_id,data,mime_type) VALUES('valve',%s,%s,'image/jpeg')",[vid,psycopg2.Binary(img)])
    db.commit()
    cur.execute("SELECT * FROM valves WHERE id=%s",[vid])
    valve=dict(cur.fetchone())
    cur.execute("SELECT id,mime_type,caption FROM photos WHERE entity_type='valve' AND entity_id=%s",[vid])
    valve['photos']=[dict(r) for r in cur.fetchall()]
    cur.close(); db.close(); return jresp(valve,201)

@app.route('/api/valves/<int:vid>', methods=['PUT'])
def update_valve(vid):
    d=request.json; db=get_db(); cur=db.cursor()
    cur.execute("""UPDATE valves SET label=%s,location=%s,position_open=%s,position_closed=%s,position_notes=%s
        WHERE id=%s""",
        [d.get('label'),d.get('location'),d.get('position_open'),d.get('position_closed'),d.get('position_notes'),vid])
    for b64 in d.get('new_photos',[]):
        img=decode_photo(b64)
        if img: cur.execute("INSERT INTO photos(entity_type,entity_id,data,mime_type) VALUES('valve',%s,%s,'image/jpeg')",[vid,psycopg2.Binary(img)])
    for pid in d.get('deleted_photo_ids',[]):
        cur.execute("DELETE FROM photos WHERE id=%s AND entity_type='valve'",[pid])
    db.commit()
    cur.execute("SELECT * FROM valves WHERE id=%s",[vid])
    valve=dict(cur.fetchone())
    cur.execute("SELECT id,mime_type,caption FROM photos WHERE entity_type='valve' AND entity_id=%s",[vid])
    valve['photos']=[dict(r) for r in cur.fetchall()]
    cur.close(); db.close(); return jresp(valve)

@app.route('/api/valves/<int:vid>', methods=['DELETE'])
def delete_valve(vid):
    db=get_db(); cur=db.cursor()
    cur.execute("DELETE FROM valves WHERE id=%s",[vid])
    db.commit(); cur.close(); db.close(); return jresp({'ok':True})

# ══════════════════════════════════════════════════════════════════
#  ROUTES — PHOTOS
# ══════════════════════════════════════════════════════════════════

@app.route('/api/photos/<int:pid>', methods=['GET'])
def get_photo(pid):
    db=get_db(); cur=db.cursor()
    cur.execute("SELECT data,mime_type FROM photos WHERE id=%s",[pid])
    row=cur.fetchone(); cur.close(); db.close()
    if not row: return jresp({'error':'Not found'},404)
    return send_file(io.BytesIO(bytes(row['data'])),mimetype=row['mime_type'])

@app.route('/api/photos/<entity_type>/<int:entity_id>', methods=['POST'])
def upload_photo(entity_type,entity_id):
    d=request.json; db=get_db(); cur=db.cursor()
    img=decode_photo(d.get('data',''))
    if not img: return jresp({'error':'Invalid photo'},400)
    cur.execute("INSERT INTO photos(entity_type,entity_id,data,mime_type,caption) VALUES(%s,%s,%s,%s,%s) RETURNING id",
        [entity_type,entity_id,psycopg2.Binary(img),d.get('mime_type','image/jpeg'),d.get('caption','')])
    pid=cur.fetchone()['id']
    db.commit(); cur.close(); db.close(); return jresp({'id':pid},201)

@app.route('/api/photos/<int:pid>/caption', methods=['PUT'])
def update_photo_caption(pid):
    d=request.json; db=get_db(); cur=db.cursor()
    cur.execute("UPDATE photos SET caption=%s WHERE id=%s",[d.get('caption'),pid])
    db.commit(); cur.close(); db.close(); return jresp({'ok':True})

@app.route('/api/photos/<int:pid>', methods=['DELETE'])
def delete_photo(pid):
    db=get_db(); cur=db.cursor()
    cur.execute("DELETE FROM photos WHERE id=%s",[pid])
    db.commit(); cur.close(); db.close(); return jresp({'ok':True})

# ══════════════════════════════════════════════════════════════════
#  ROUTES — WORKBOOK PDF
# ══════════════════════════════════════════════════════════════════

@app.route('/api/students/<int:sid>/workbook', methods=['GET'])
def get_workbook(sid):
    db=get_db(); cur=db.cursor()
    cur.execute("SELECT * FROM students WHERE id=%s",[sid])
    student=dict(cur.fetchone() or {})
    if not student: return jresp({'error':'Not found'},404)
    cur.execute("SELECT * FROM pools WHERE student_id=%s",[sid])
    pool=dict(cur.fetchone() or {})
    cur.execute("SELECT * FROM equipment WHERE student_id=%s ORDER BY sort_order,id",[sid])
    equipment=[dict(r) for r in cur.fetchall()]
    cur.execute("SELECT * FROM valves WHERE student_id=%s ORDER BY sort_order,id",[sid])
    valves_data=[dict(r) for r in cur.fetchall()]
    photo_map={}
    for eq in equipment:
        cur.execute("SELECT id,mime_type,caption,data FROM photos WHERE entity_type='equipment' AND entity_id=%s ORDER BY id LIMIT 4",[eq['id']])
        rows=cur.fetchall()
        if rows: photo_map[('equipment',eq['id'])]=[dict(r) for r in rows]
    for v in valves_data:
        cur.execute("SELECT id,mime_type,caption,data FROM photos WHERE entity_type='valve' AND entity_id=%s ORDER BY id LIMIT 4",[v['id']])
        rows=cur.fetchall()
        if rows: photo_map[('valve',v['id'])]=[dict(r) for r in rows]
    if pool.get('id'):
        cur.execute("SELECT id,mime_type,caption,data FROM photos WHERE entity_type='pool' AND entity_id=%s ORDER BY id LIMIT 1",[pool['id']])
        rows=cur.fetchall()
        if rows: photo_map[('pool',pool['id'])]=[dict(r) for r in rows]
    cur.close(); db.close()
    pdf=build_workbook(student,pool,equipment,valves_data,photo_map)
    safe=student['name'].replace(' ','_').replace('/','_')
    resp=make_response(pdf)
    resp.headers['Content-Type']='application/pdf'
    resp.headers['Content-Disposition']=f'attachment; filename="pool-school-{safe}.pdf"'
    return resp

@app.route('/api/token/<token>/workbook', methods=['GET'])
def get_workbook_by_token(token):
    db=get_db(); cur=db.cursor()
    cur.execute("SELECT id FROM students WHERE token=%s",[token])
    row=cur.fetchone(); cur.close(); db.close()
    if not row: return jresp({'error':'Not found'},404)
    return get_workbook(row['id'])

# ══════════════════════════════════════════════════════════════════
#  STARTUP
# ══════════════════════════════════════════════════════════════════

with app.app_context():
    try:
        init_db()
        print("Pool School database ready.")
    except Exception as e:
        print(f"DB init error: {e}")

if __name__=='__main__':
    port=int(os.environ.get('PORT',5050))
    app.run(host='0.0.0.0',port=port)
