"""Informe final de sensibilizaciones en Word (.docx) - app ENCUESTAS.

Uso desde Flask:
    datos = cargar_datos(conn, anio)          # anio=None -> todas las jornadas
    docx_bytes = generar_informe_word(datos)

Las tablas, porcentajes y graficas salen de la base de datos.
Los textos de analisis, conclusiones y recomendaciones quedan como espacios
resaltados en amarillo para que los escriba el equipo.
"""
import io
import os
from datetime import date

from docx import Document
from docx.enum.section import WD_ORIENT
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_COLOR_INDEX, WD_BREAK
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, Cm, RGBColor
from PIL import Image, ImageDraw, ImageFont

NAVY = '1F3A5F'
GRIS = 'EEF2F7'

# ---------------------------------------------------------------------------
#  Definicion de las encuestas
# ---------------------------------------------------------------------------
PRESABER_TEXTO = {
    'Q1': 'No tratar con respeto, imparcialidad y rectitud a las personas con quienes tenga relación por razón del servicio',
    'Q2': 'Solicitar directa o indirectamente dádivas, agasajos, regalos, favores o cualquier otra clase de beneficio',
    'Q3': 'Ejecutar actos de violencia contra superiores, subalternos o compañeros de trabajo, demás servidores públicos o injuriarlos o calumniarlos',
    'Q4': 'No dedicar la totalidad del tiempo reglamentario de trabajo al desempeño de las funciones encomendadas, salvo las excepciones legales',
    'Q5': 'Incumplir con el horario de trabajo establecido por la Alcaldía Distrital de Santiago de Cali',
    'Q6': 'Omitir, retardar o no suministrar debida y oportuna respuesta a las peticiones respetuosas de los particulares o a solicitudes de las autoridades',
    'Q7': 'No acreditar los requisitos exigidos por la ley para la posesión y el desempeño del cargo',
    'Q8': 'No capacitarse y actualizarse en el área donde desempeña su función',
}
PRESABER_CORTO = {
    'Q1': 'No tratar con respeto', 'Q2': 'Solicitar dádivas', 'Q3': 'Actos de violencia',
    'Q4': 'No dedicar el tiempo laboral', 'Q5': 'Incumplir el horario', 'Q6': 'Omitir respuesta a peticiones',
    'Q7': 'No acreditar requisitos del cargo', 'Q8': 'No capacitarse',
}

QUIZ_TEXTO = {
    'P1': '¿Qué funciones adelanta el Departamento Administrativo de Control Disciplinario Interno de Instrucción?',
    'P2': '¿Mediante qué procedimientos se puede adelantar la acción disciplinaria?',
    'P3': 'Las faltas disciplinarias se clasifican en:',
    'P4': '¿Quiénes son sujetos disciplinables?',
    'P5': '¿Cuáles son medios de prueba en la acción disciplinaria?',
    'P6': '¿Quiénes ejercen la acción disciplinaria?',
    'P7': 'Una diferencia entre Control Disciplinario Interno de Instrucción y Control Interno:',
    'P8': 'El Auto Inhibitorio que profiera el Departamento Administrativo de Control Disciplinario:',
}
QUIZ_CORTO = {
    'P1': 'Funciones', 'P2': 'Procedim.', 'P3': 'Clasif. faltas', 'P4': 'Sujetos',
    'P5': 'Medios prueba', 'P6': 'Quién ejerce', 'P7': 'Ctrl. Disc. vs Interno', 'P8': 'Auto inhib.',
}
QUIZ_NOMBRE = {
    'P1': 'Funciones del Departamento', 'P2': 'Procedimientos disciplinarios', 'P3': 'Clasificación de las faltas',
    'P4': 'Sujetos disciplinables', 'P5': 'Medios de prueba', 'P6': 'Quiénes ejercen la acción',
    'P7': 'Control Disciplinario vs Control Interno', 'P8': 'Auto inhibitorio',
}
QUIZ_OPCIONES = {
    'P1': ['Reformatoria, preventiva', 'Preventiva, Correctiva', 'Instructiva, preventiva', 'Ninguna de las anteriores'],
    'P2': ['Verbal y Ordinario conforme a la Ley 2094 de 2021 modificó la Ley 1952 de 2019', 'Ordinario y Sancionatorio', 'Verbal conforme a la Ley 1952 de 2019 Código General Disciplinario.', 'a y c son correctas'],
    'P3': ['Sancionatoria y no sancionatoria', 'dolosa y culposa', 'Gravísimas, Graves y Leves', 'Todas las anteriores'],
    'P4': ['Servidores públicos, aunque se encuentren retirados del servicio y particulares contemplados en la ley disciplinaria.', 'Empleados públicos, trabajadores Oficiales y particulares.', 'Empleados públicos, elección popular y contratistas.', 'Ninguna de las anteriores.'],
    'P5': ['la confesión y el testimonio', 'Inspección disciplinaria y peritación', 'documentos e inspección disciplinaria', 'Todas las anteriores'],
    'P6': ['Procuraduría General de la Nación, Personerías Municipales y Distritales, Oficinas de Control Disciplinario Interno.', 'Contaduría General de la Nación, Personerías Municipales, Oficinas de Control Disciplinario Interno', 'Control Interno, Personerías Municipales', 'Ninguna de las anteriores.'],
    'P7': ['Pertenece a la Administración Central Municipal / No pertenece a la Administración Central Municipal', 'Tiene poder sancionatorio / No tiene poder sancionatorio', 'Realiza control interno / Realiza control externo', 'Ninguna de las anteriores.'],
    'P8': ['Admitir recursos y hace tránsito a cosa juzgada.', 'se puede volver a iniciar el proceso disciplinario si reúne los requisitos de la queja.', 'NO hace tránsito a cosa juzgada y admite recursos.', 'b y c son correctas.'],
}
LETRAS = 'abcd'

CIUD_TEXTO = {
    3: '¿El Departamento Administrativo de Control Disciplinario Interno se encarga de ejercer la acción disciplinaria a los servidores públicos de la planta central de la alcaldía de Santiago de Cali?',
    4: '¿La queja debe presentarse mediante escrito o verbalmente, suministrando datos completos, con relación clara y detallada de la posible falta disciplinaria del servidor público, precisando fecha y lugar de ocurrencia, así como el presunto responsable?',
    5: '¿Se puede presentar una queja de forma anónima, cuando se refiera a hechos concretos, de posible ocurrencia, con autor determinado o determinable, y se suministren pruebas que permitan adelantar la actuación de oficio?',
    6: '¿Después de haber radicado una queja disciplinaria puedo desistir de ella?',
    7: 'El servidor público que se dirija al usuario de forma displicente, con desdén o con tono fuerte, de tal forma que pareciera que lo estuviera regañando o queriendo demostrar con su tono de voz mucha autoridad. ¿Estará incurriendo en una falta disciplinaria?',
}
CIUD_CORTO = {3: 'Competencia del Departamento', 4: 'Requisitos de la queja', 5: 'Queja anónima',
              6: 'Desistir de la queja', 7: 'Trato displicente'}

PALETA = [(31, 111, 208), (25, 167, 184), (242, 140, 40), (140, 140, 140), (120, 80, 160)]


# ---------------------------------------------------------------------------
#  Utilidades
# ---------------------------------------------------------------------------
def _norm(s):
    s = ' '.join(str(s or '').split())
    return s.upper() if s else 'SIN ORGANISMO'


def _pct(a, b):
    return (a * 100.0 / b) if b else 0.0


def _fp(v, dec=1):
    return ('%.*f' % (dec, v)).replace('.', ',') + ' %'


def _n(v):
    return f"{int(v):,}".replace(',', '.')


def _rgb(t):
    return RGBColor(t[0], t[1], t[2])


def _hex(t):
    return '%02X%02X%02X' % t


def _pv(v):
    return float(str(v).replace(' %', '').replace(',', '.'))


def _azul(v):
    fondo, _txt = _heat(_pv(v), 100.0, (255, 255, 255), (90, 150, 225))
    return fondo, '000000'


def _heat(v, vmax=100.0, base=(255, 255, 255), fin=(205, 60, 40)):
    t = max(0.0, min(1.0, v / float(vmax))) if vmax else 0.0
    c = tuple(int(base[i] + (fin[i] - base[i]) * t) for i in range(3))
    txt = 'FFFFFF' if t > 0.75 else '000000'
    return _hex(c), txt


def _font(size):
    try:
        import reportlab
        ruta = os.path.join(os.path.dirname(reportlab.__file__), 'fonts', 'Vera.ttf')
        return ImageFont.truetype(ruta, size)
    except Exception:
        return ImageFont.load_default()


# ---------------------------------------------------------------------------
#  Graficas (Pillow, sin dependencias extra)
# ---------------------------------------------------------------------------
def _png(img):
    b = io.BytesIO()
    img.save(b, format='PNG', optimize=True)
    b.seek(0)
    return b


def pie_png(valores, size=330):
    """Torta con el porcentaje dentro de cada porcion."""
    k = 3
    S = size * k
    img = Image.new('RGB', (S, S), 'white')
    d = ImageDraw.Draw(img)
    m = int(S * 0.04)
    caja = [m, m, S - m, S - m]
    tot = float(sum(valores))
    if tot <= 0:
        d.ellipse(caja, fill=(225, 228, 233))
    else:
        ang = -90.0
        pos = []
        for i, v in enumerate(valores):
            if v <= 0:
                continue
            fin = ang + 360.0 * v / tot
            if v == tot:
                d.ellipse(caja, fill=PALETA[i % len(PALETA)])
            else:
                d.pieslice(caja, ang, fin, fill=PALETA[i % len(PALETA)], outline='white', width=3)
            pos.append((i, v, (ang + fin) / 2.0))
            ang = fin
        import math
        f = _font(int(S * 0.075))
        cx = cy = S / 2.0
        r = (S / 2.0 - m) * 0.62
        for i, v, a in pos:
            p = 100.0 * v / tot
            if p < 6:
                continue
            x = cx + r * math.cos(math.radians(a))
            y = cy + r * math.sin(math.radians(a))
            t = '%d%%' % round(p)
            w = d.textlength(t, font=f)
            d.text((x - w / 2.0, y - S * 0.04), t, fill='white', font=f)
    return _png(img.resize((size, size), Image.LANCZOS))


def barras_png(etiquetas, valores, ancho=900, color=(31, 58, 95), maximo=100.0):
    """Barras horizontales (0-100 %) con el valor al final."""
    k = 2
    fh = 15 * k
    alto_fila = 30 * k
    izq = 310 * k
    W = ancho * k
    H = alto_fila * len(etiquetas) + 20 * k
    img = Image.new('RGB', (W, H), 'white')
    d = ImageDraw.Draw(img)
    f = _font(fh)
    util = W - izq - 70 * k
    for i, (e, v) in enumerate(zip(etiquetas, valores)):
        y = 10 * k + i * alto_fila
        d.text((8 * k, y + 5 * k), e, fill=(40, 40, 40), font=f)
        d.rectangle([izq, y + 3 * k, izq + util, y + alto_fila - 7 * k], fill=(238, 242, 247))
        w = int(util * min(v, maximo) / maximo)
        if w > 0:
            d.rectangle([izq, y + 3 * k, izq + w, y + alto_fila - 7 * k], fill=color)
        d.text((izq + w + 6 * k, y + 5 * k), _fp(v), fill=(40, 40, 40), font=f)
    return _png(img.resize((ancho, H // k), Image.LANCZOS))


def barras_sino_png(pct_si, pct_no, ancho=520, alto=300):
    """Dos barras verticales (SI / NO) con el porcentaje encima, escala 0-100 %."""
    k = 2
    W, H = ancho * k, alto * k
    img = Image.new('RGB', (W, H), 'white')
    d = ImageDraw.Draw(img)
    f = _font(13 * k)
    izq, der, arr, aba = 52 * k, 14 * k, 26 * k, 36 * k
    x0, x1, y0, y1 = izq, W - der, arr, H - aba
    for v in (0, 20, 40, 60, 80, 100):
        y = y1 - (y1 - y0) * v / 100.0
        d.line([x0, y, x1, y], fill=(222, 226, 231), width=k)
        t = '%d%%' % v
        d.text((x0 - 8 * k - d.textlength(t, font=f), y - 8 * k), t, fill=(90, 90, 90), font=f)
    ancho_b = (x1 - x0) * 0.26
    for i, (nombre, v) in enumerate((('SI', pct_si), ('NO', pct_no))):
        cx = x0 + (x1 - x0) * (0.30 + 0.40 * i)
        top = y1 - (y1 - y0) * max(0.0, min(100.0, v)) / 100.0
        if v > 0:
            d.rectangle([cx - ancho_b / 2, top, cx + ancho_b / 2, y1], fill=PALETA[0])
        t = _fp(v)
        d.text((cx - d.textlength(t, font=f) / 2, top - 18 * k), t, fill=(40, 40, 40), font=f)
        d.text((cx - d.textlength(nombre, font=f) / 2, y1 + 8 * k), nombre, fill=(40, 40, 40), font=f)
    return _png(img.resize((ancho, alto), Image.LANCZOS))


def _graficas_sino(doc, items):
    """items: lista de (texto de la pregunta, pct_si, pct_no). Dos graficas por fila, con la pregunta al pie."""
    t = doc.add_table(rows=0, cols=2)
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    t.autofit = False
    for ini in range(0, len(items), 2):
        fila = t.add_row()
        trPr = fila._tr.get_or_add_trPr()
        cs_ = OxmlElement('w:cantSplit')
        cs_.set(qn('w:val'), 'true')
        trPr.append(cs_)
        for j in range(2):
            cel = fila.cells[j]
            cel.width = Cm(8.5)
            if ini + j >= len(items):
                continue
            texto, ps, pn = items[ini + j]
            pp = cel.paragraphs[0]
            pp.alignment = WD_ALIGN_PARAGRAPH.CENTER
            pp.paragraph_format.space_after = Pt(0)
            pp.add_run().add_picture(barras_sino_png(ps, pn), width=Cm(7.6))
            cp = cel.add_paragraph()
            cp.alignment = WD_ALIGN_PARAGRAPH.CENTER
            cp.paragraph_format.space_after = Pt(8)
            rr = cp.add_run(texto)
            rr.font.size = Pt(7.5)
    doc.add_paragraph().paragraph_format.space_after = Pt(2)


# ---------------------------------------------------------------------------
#  Carga de datos desde la base
# ---------------------------------------------------------------------------
def _rango(anio):
    if anio:
        return " AND j.fecha >= %s AND j.fecha < %s", [date(anio, 1, 1), date(anio + 1, 1, 1)]
    return "", []


UNIDAD_QUIZ = ("COALESCE(NULLIF(TRIM(p.nom_ins_educativa),''), "
               "NULLIF(TRIM(p.nombre_organismo),''), 'Sin organismo')")
UNIDAD_PRES = ("COALESCE(NULLIF(TRIM(p.institucion_educativa),''), "
               "NULLIF(TRIM(p.organismo),''), 'Sin organismo')")


def asegurar_columna_asistentes(conn):
    """Crea la columna jornadas.asistentes si todavia no existe (no hace nada si ya esta)."""
    try:
        cur = conn.cursor()
        cur.execute("ALTER TABLE jornadas ADD COLUMN IF NOT EXISTS asistentes INT")
        conn.commit()
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass


def cargar_datos(conn, anio=None):
    """Lee de la base todo lo necesario. Devuelve un dict de datos simples."""
    asegurar_columna_asistentes(conn)
    rg, par = _rango(anio)
    cur = conn.cursor()
    datos = {'anio': anio, 'lista': [], 'jornadas': {'SERVIDOR': 0, 'CIUDADANO': 0, 'otras': 0},
             'presaber': {}, 'quiz': {}, 'ciud': {'n': 0, 'q': {}, 'cap': [0, 0], 'queja': [0, 0]}}
    nombres = {}

    def unidad(txt):
        k = _norm(txt)
        nombres.setdefault(k, ' '.join(str(txt or '').split()) or 'Sin organismo')
        return k

    cur.execute("SELECT UPPER(COALESCE(j.tipo_publico,'SERVIDOR')) AS tipo, COUNT(*) AS n "
                "FROM jornadas j WHERE 1=1" + rg + " GROUP BY 1", par)
    for r in cur.fetchall():
        t = str(r['tipo'])
        datos['jornadas'][t if t in ('SERVIDOR', 'CIUDADANO') else 'otras'] += int(r['n'])

    cur.execute(
        "SELECT j.id_jornada, j.nombre, j.fecha, UPPER(COALESCE(j.tipo_publico,'SERVIDOR')) AS tipo, "
        "COALESCE(NULLIF(TRIM(j.nom_ins_educativa),''), NULLIF(TRIM(j.nombre_organismo),''), 'Sin organismo') AS unidad, "
        "j.asistentes AS asistentes, "
        "(SELECT COUNT(*) FROM presaber x WHERE x.id_jornada = j.id_jornada) AS n_pres, "
        "(SELECT COUNT(*) FROM preguntas x WHERE x.id_jornada = j.id_jornada) AS n_quiz, "
        "(SELECT COUNT(*) FROM encuestas_ciudadanos x WHERE x.id_jornada = j.id_jornada) AS n_ciud "
        "FROM jornadas j WHERE 1=1" + rg + " ORDER BY j.fecha, j.id_jornada", par)
    for r in cur.fetchall():
        a = r['asistentes']
        datos['lista'].append({
            'id': r['id_jornada'], 'nombre': r['nombre'], 'fecha': r['fecha'], 'tipo': str(r['tipo']),
            'unidad': ' '.join(str(r['unidad'] or '').split()) or 'Sin organismo',
            'asistentes': int(a) if a is not None else None,
            'n_pres': int(r['n_pres']), 'n_quiz': int(r['n_quiz']), 'n_ciud': int(r['n_ciud'])})

    # presaber
    cur.execute("SELECT " + UNIDAD_PRES + " AS unidad, COUNT(*) AS n FROM presaber p "
                "JOIN jornadas j ON j.id_jornada = p.id_jornada WHERE 1=1" + rg + " GROUP BY 1", par)
    for r in cur.fetchall():
        k = unidad(r['unidad'])
        u = datos['presaber'].setdefault(k, {'n': 0, 'q': {q: [0, 0] for q in PRESABER_TEXTO}})
        u['n'] += int(r['n'])
    for q in PRESABER_TEXTO:
        c = q.lower()
        cur.execute("SELECT " + UNIDAD_PRES + " AS unidad, UPPER(TRIM(p.%s)) AS resp, COUNT(*) AS n "
                    "FROM presaber p JOIN jornadas j ON j.id_jornada = p.id_jornada "
                    "WHERE p.%s IS NOT NULL" % (c, c) + rg + " GROUP BY 1, 2", par)
        for r in cur.fetchall():
            k = unidad(r['unidad'])
            u = datos['presaber'].setdefault(k, {'n': 0, 'q': {x: [0, 0] for x in PRESABER_TEXTO}})
            if r['resp'] == 'SI':
                u['q'][q][0] += int(r['n'])
            elif r['resp'] == 'NO':
                u['q'][q][1] += int(r['n'])

    # quiz servidores
    cur.execute("SELECT " + UNIDAD_QUIZ + " AS unidad, COUNT(*) AS n FROM preguntas p "
                "JOIN jornadas j ON j.id_jornada = p.id_jornada WHERE 1=1" + rg + " GROUP BY 1", par)
    for r in cur.fetchall():
        k = unidad(r['unidad'])
        u = datos['quiz'].setdefault(k, {'n': 0, 'p': {x: [0] * 5 for x in QUIZ_TEXTO}})
        u['n'] += int(r['n'])
    for q in QUIZ_TEXTO:
        c = q.lower()
        cur.execute("SELECT " + UNIDAD_QUIZ + " AS unidad, p.%s AS resp, COUNT(*) AS n "
                    "FROM preguntas p JOIN jornadas j ON j.id_jornada = p.id_jornada "
                    "WHERE p.%s IS NOT NULL" % (c, c) + rg + " GROUP BY 1, 2", par)
        for r in cur.fetchall():
            k = unidad(r['unidad'])
            u = datos['quiz'].setdefault(k, {'n': 0, 'p': {x: [0] * 5 for x in QUIZ_TEXTO}})
            letra = str(r['resp']).strip().lower()[:1]
            i = LETRAS.find(letra) if letra else -1
            u['p'][q][i if i >= 0 else 4] += int(r['n'])

    # ciudadanos
    cur.execute("SELECT COUNT(*) AS n FROM encuestas_ciudadanos e "
                "JOIN jornadas j ON j.id_jornada = e.id_jornada WHERE 1=1" + rg, par)
    datos['ciud']['n'] = int(cur.fetchone()['n'])
    for i in range(1, 8):
        cur.execute('SELECT UPPER(TRIM(e."Pregunta_%d")) AS resp, COUNT(*) AS n FROM encuestas_ciudadanos e '
                    'JOIN jornadas j ON j.id_jornada = e.id_jornada WHERE e."Pregunta_%d" IS NOT NULL'
                    % (i, i) + rg + ' GROUP BY 1', par)
        si = no = 0
        for r in cur.fetchall():
            if r['resp'] == 'SI':
                si += int(r['n'])
            elif r['resp'] == 'NO':
                no += int(r['n'])
        if i == 1:
            datos['ciud']['cap'] = [si, no]
        elif i == 2:
            datos['ciud']['queja'] = [si, no]
        else:
            datos['ciud']['q'][i] = [si, no]

    datos['nombres'] = nombres
    return datos


# ---------------------------------------------------------------------------
#  Helpers de Word
# ---------------------------------------------------------------------------
def _sombra(celda, hexcolor):
    tcPr = celda._tc.get_or_add_tcPr()
    for e in tcPr.findall(qn('w:shd')):
        tcPr.remove(e)
    shd = OxmlElement('w:shd')
    shd.set(qn('w:val'), 'clear')
    shd.set(qn('w:color'), 'auto')
    shd.set(qn('w:fill'), hexcolor)
    tcPr.append(shd)


def _bordes(tabla, color='C5CCD6'):
    tblPr = tabla._tbl.tblPr
    b = OxmlElement('w:tblBorders')
    for lado in ('top', 'left', 'bottom', 'right', 'insideH', 'insideV'):
        e = OxmlElement('w:' + lado)
        e.set(qn('w:val'), 'single')
        e.set(qn('w:sz'), '4')
        e.set(qn('w:space'), '0')
        e.set(qn('w:color'), color)
        b.append(e)
    tblPr.append(b)


def _celda(celda, texto, negrita=False, color=None, tam=8.5, alin=None):
    celda.text = ''
    p = celda.paragraphs[0]
    p.paragraph_format.space_after = Pt(0)
    p.paragraph_format.space_before = Pt(0)
    if alin == 'c':
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    elif alin == 'r':
        p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    r = p.add_run(str(texto))
    r.font.size = Pt(tam)
    r.bold = negrita
    if color:
        r.font.color.rgb = RGBColor.from_string(color)


def tabla(doc, enc, filas, anchos, alin=None, tam=8.5, sombrear=None, negrita_ultima=False):
    """enc: encabezados. filas: lista de listas. anchos en cm.
    alin: lista 'l'/'c'/'r' por columna. sombrear(f, c, valor)->(fondo, texto) o None."""
    t = doc.add_table(rows=1, cols=len(enc))
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    t.autofit = False
    _bordes(t)
    alin = alin or ['l'] + ['c'] * (len(enc) - 1)
    for i, e in enumerate(enc):
        c = t.rows[0].cells[i]
        _celda(c, e, True, 'FFFFFF', tam, 'c' if i else 'l')
        _sombra(c, NAVY)
    # repetir encabezado
    trPr = t.rows[0]._tr.get_or_add_trPr()
    h = OxmlElement('w:tblHeader')
    h.set(qn('w:val'), 'true')
    trPr.append(h)
    for fi, fila in enumerate(filas):
        cells = t.add_row().cells
        ult = negrita_ultima and fi == len(filas) - 1
        for i, v in enumerate(fila):
            _celda(cells[i], v, ult, None, tam, alin[i])
            if ult:
                _sombra(cells[i], GRIS)
            elif sombrear:
                r = sombrear(fi, i, v)
                if r:
                    _sombra(cells[i], r[0])
                    for run in cells[i].paragraphs[0].runs:
                        run.font.color.rgb = RGBColor.from_string(r[1])
            elif fi % 2:
                _sombra(cells[i], 'F7F9FC')
        # no partir filas entre paginas
        trPr = t.rows[-1]._tr.get_or_add_trPr()
        cs = OxmlElement('w:cantSplit')
        cs.set(qn('w:val'), 'true')
        trPr.append(cs)
    for i, w in enumerate(anchos):
        t.columns[i].width = Cm(w)
    for row in t.rows:
        for i, w in enumerate(anchos):
            row.cells[i].width = Cm(w)
    doc.add_paragraph().paragraph_format.space_after = Pt(2)
    return t


def _campo(par, instruccion, texto=''):
    r = par.add_run()
    a = OxmlElement('w:fldChar')
    a.set(qn('w:fldCharType'), 'begin')
    r._r.append(a)
    r2 = par.add_run()
    it = OxmlElement('w:instrText')
    it.set(qn('xml:space'), 'preserve')
    it.text = instruccion
    r2._r.append(it)
    r3 = par.add_run()
    s = OxmlElement('w:fldChar')
    s.set(qn('w:fldCharType'), 'separate')
    r3._r.append(s)
    par.add_run(texto)
    r4 = par.add_run()
    e = OxmlElement('w:fldChar')
    e.set(qn('w:fldCharType'), 'end')
    r4._r.append(e)


def _placeholder(doc, texto):
    p = doc.add_paragraph()
    r = p.add_run('[ ' + texto + ' ]')
    r.font.highlight_color = WD_COLOR_INDEX.YELLOW
    r.italic = True
    return p


def _parrafo(doc, texto, negrita=False, tam=10.5, alin=None, despues=6):
    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(despues)
    if alin == 'j':
        p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    elif alin == 'c':
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p.add_run(texto)
    r.bold = negrita
    r.font.size = Pt(tam)
    return p


def _estilos(doc):
    st = doc.styles['Normal']
    st.font.name = 'Arial'
    st.font.size = Pt(10.5)
    st.element.rPr.rFonts.set(qn('w:eastAsia'), 'Arial')
    for lvl, tam in ((1, 16), (2, 13), (3, 11)):
        h = doc.styles['Heading %d' % lvl]
        h.font.name = 'Arial'
        h.font.size = Pt(tam)
        h.font.bold = True
        h.font.color.rgb = RGBColor.from_string(NAVY)
        h.element.rPr.rFonts.set(qn('w:eastAsia'), 'Arial')
        h.paragraph_format.space_before = Pt(14 if lvl == 1 else 10)
        h.paragraph_format.space_after = Pt(6)
        h.paragraph_format.keep_with_next = True


def _pie_pagina(doc):
    sec = doc.sections[0]
    p = sec.footer.paragraphs[0]
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p.add_run('Informe final de sensibilizaciones - Página ')
    r.font.size = Pt(8)
    _campo(p, 'PAGE', '1')
    for rr in p.runs:
        rr.font.size = Pt(8)


def _imagen(doc, buf, ancho_cm, centrar=True):
    doc.add_picture(buf, width=Cm(ancho_cm))
    if centrar:
        doc.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER


def _salto(doc):
    doc.add_page_break()


# ---------------------------------------------------------------------------
#  Calculos
# ---------------------------------------------------------------------------
def _tot_presaber(datos):
    t = {q: [0, 0] for q in PRESABER_TEXTO}
    for u in datos['presaber'].values():
        for q in t:
            t[q][0] += u['q'][q][0]
            t[q][1] += u['q'][q][1]
    return t


def _tot_quiz(datos):
    t = {q: [0] * 5 for q in QUIZ_TEXTO}
    for u in datos['quiz'].values():
        for q in t:
            for i in range(5):
                t[q][i] += u['p'][q][i]
    return t


def _nombre(datos, k):
    return datos['nombres'].get(k, k.title())


def _orden(datos, d):
    return sorted(d.keys(), key=lambda k: (-d[k]['n'], k))


def _top(lista, cuantos=3):
    """lista: [(nombre, pct, n)] -> texto con los mayores."""
    base = [x for x in lista if x[2] >= 5] or lista
    base = sorted(base, key=lambda x: -x[1])[:cuantos]
    return ', '.join('%s (%s)' % (n, _fp(p)) for n, p, _ in base)


# ---------------------------------------------------------------------------
#  Generador
# ---------------------------------------------------------------------------
def generar_informe_word(datos, titulo_proyecto='FORTALECIMIENTO DE LA GESTIÓN DISCIPLINARIA EN SANTIAGO DE CALI'):
    doc = Document()
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Cm(21.59), Cm(27.94)
    sec.orientation = WD_ORIENT.PORTRAIT
    sec.left_margin = sec.right_margin = Cm(2.0)
    sec.top_margin = sec.bottom_margin = Cm(2.0)
    _estilos(doc)
    _pie_pagina(doc)

    anio = datos.get('anio')
    etiqueta = str(anio) if anio else 'todas las jornadas'
    n_pres = sum(u['n'] for u in datos['presaber'].values())
    n_quiz = sum(u['n'] for u in datos['quiz'].values())
    n_ciud = datos['ciud']['n']
    jor = datos['jornadas']
    unidades_pres = _orden(datos, datos['presaber'])
    unidades_quiz = _orden(datos, datos['quiz'])

    # ---------------- Portada ----------------
    for _ in range(5):
        doc.add_paragraph()
    _parrafo(doc, 'INFORME FINAL', True, 26, 'c', 18)
    _parrafo(doc, titulo_proyecto, True, 15, 'c', 6)
    _parrafo(doc, 'Vigencia: ' + etiqueta, False, 13, 'c', 30)
    _parrafo(doc, 'DEPARTAMENTO ADMINISTRATIVO DE CONTROL DISCIPLINARIO INTERNO DE INSTRUCCIÓN', True, 12, 'c', 40)
    p = _placeholder(doc, 'Supervisor del contrato e informe: nombre y cargo')
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p = _placeholder(doc, 'Elaborado por: nombres y calidad (contratistas)')
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    for _ in range(4):
        doc.add_paragraph()
    _parrafo(doc, 'Distrito de Santiago de Cali, %s' % date.today().strftime('%d/%m/%Y'), False, 11, 'c')
    _salto(doc)

    # ---------------- Tabla de contenido ----------------
    doc.add_heading('Tabla de contenido', 1)
    toc_ancla = doc.add_paragraph()
    _salto(doc)

    # ---------------- 1 a 3 (texto manual) ----------------
    doc.add_heading('1. Introducción', 1)
    _placeholder(doc, 'Texto de introducción: marco normativo, competencias del Departamento, función preventiva y proyecto')
    doc.add_heading('2. Objetivos', 1)
    _placeholder(doc, 'Objetivo general y objetivos específicos del proyecto')
    doc.add_heading('3. Metodología y diseño del proyecto', 1)
    _parrafo(doc,
             'El estudio es de tipo cuantitativo. Los datos se recolectaron con el aplicativo ENCUESTAS mediante los '
             'cuestionarios Pre saber y Quiz aplicados a los servidores públicos (8 preguntas cada uno) y el cuestionario '
             'de orientación aplicado a los ciudadanos (5 preguntas de falso/verdadero). Las respuestas se tabularon '
             'directamente desde la base de datos del aplicativo, por jornada y por organismo o institución educativa.',
             alin='j')
    _placeholder(doc, 'Complemente: contenido temático de las jornadas, duración, modalidad, cronograma y herramientas')

    # ---------------- 4 Resultados generales ----------------
    doc.add_heading('4. Resultados generales de las jornadas de orientación', 1)
    _parrafo(doc, 'Vigencia analizada: %s.' % etiqueta)
    filas = [
        ['Jornadas con servidores públicos', _n(jor['SERVIDOR'])],
        ['Jornadas con ciudadanos', _n(jor['CIUDADANO'])],
        ['Servidores públicos orientados (cuestionario Pre saber)', _n(n_pres)],
        ['Cuestionarios Quiz de servidores públicos', _n(n_quiz)],
        ['Ciudadanos orientados', _n(n_ciud)],
        ['Asistentes registrados en las jornadas', _n(sum(j['asistentes'] or 0 for j in datos.get('lista', [])))],
        ['Organismos / instituciones educativas con Pre saber', _n(len(unidades_pres))],
        ['Organismos / instituciones educativas con Quiz', _n(len(unidades_quiz))],
    ]
    tabla(doc, ['Indicador', 'Total'], filas, [12.5, 4.5], ['l', 'c'], 9.5)
    doc.add_paragraph()
    _parrafo(doc,
             'En total se orientaron %s servidores públicos y %s ciudadanos del Distrito Especial de Santiago de Cali.'
             % (_n(n_pres), _n(n_ciud)), alin='j')
    lista = datos.get('lista', [])
    con_asis = [j for j in lista if j['asistentes'] is not None]
    if con_asis:
        tot_asis = sum(j['asistentes'] for j in con_asis)
        _parrafo(doc, 'Según la cantidad de asistentes registrada en cada jornada, participaron %s personas en %s '
                      'jornadas.' % (_n(tot_asis), _n(len(con_asis))), alin='j')
    sin_asis = len(lista) - len(con_asis)
    if sin_asis:
        _placeholder(doc, '%s jornada(s) no tienen registrada la cantidad de asistentes; complétela en el aplicativo '
                          '(módulo Jornadas) y vuelva a generar el informe' % sin_asis)
    doc.add_heading('4.1 Asistentes y encuestados por jornada', 2)
    filas = []
    for j in lista:
        enc = j['n_pres'] + j['n_ciud']
        asis = j['asistentes']
        filas.append([str(j['fecha'])[:10], j['nombre'], j['unidad'],
                      _n(asis) if asis is not None else '-', _n(j['n_pres']), _n(j['n_ciud']),
                      _fp(_pct(enc, asis), 0) if asis else '-'])
    if filas:
        tot_a = sum(j['asistentes'] or 0 for j in lista)
        tot_p = sum(j['n_pres'] for j in lista)
        tot_c = sum(j['n_ciud'] for j in lista)
        filas.append(['', 'TOTAL', '', _n(tot_a), _n(tot_p), _n(tot_c),
                      _fp(_pct(tot_p + tot_c, tot_a), 0) if tot_a else '-'])
        tabla(doc, ['Fecha', 'Jornada', 'Organismo / I.E.', 'Asistentes', 'Servidores encuestados',
                    'Ciudadanos encuestados', 'Participación'], filas,
              [1.9, 4.6, 3.5, 1.8, 1.9, 1.9, 1.8], ['l', 'l', 'l', 'c', 'c', 'c', 'c'], 7.5, None, True)
        _parrafo(doc, 'Participación = encuestados (Pre saber + ciudadanos) / asistentes de la jornada.', tam=8.5)
    por_org = {}
    for j in lista:
        o = por_org.setdefault(_norm(j['unidad']), [j['unidad'], 0, 0, 0])
        o[1] += 1
        o[2] += j['asistentes'] or 0
        o[3] += j['n_pres'] + j['n_ciud']
    if por_org:
        doc.add_heading('4.2 Asistentes por organismo', 2)
        filas = [[v[0], _n(v[1]), _n(v[2]), _n(v[3])] for v in sorted(por_org.values(), key=lambda v: (-v[2], v[0]))]
        tabla(doc, ['Organismo / Institución educativa', 'Jornadas', 'Asistentes', 'Encuestados'], filas,
              [9.2, 2.6, 2.6, 2.6], ['l', 'c', 'c', 'c'], 8.5)
    _placeholder(doc, 'Indique la meta del proyecto y su cumplimiento (por ejemplo: meta 791 servidores y 422 ciudadanos)')

    # ---------------- 5 Presaber ----------------
    _salto(doc)
    doc.add_heading('5. Resultados del cuestionario Pre saber a servidores públicos', 1)
    doc.add_heading('5.1 Preguntas del formulario', 2)
    for q, t in PRESABER_TEXTO.items():
        _parrafo(doc, '• ' + t, tam=9.5, despues=2)
    _parrafo(doc, 'Las ocho conductas corresponden a faltas disciplinarias; por tanto, la respuesta correcta es SI '
                  '(acierto) y la respuesta NO se cuenta como error.', tam=9.5)
    doc.add_heading('5.2 Resultado general', 2)
    tot = _tot_presaber(datos)
    etiquetas, valores, filas = [], [], []
    for q in PRESABER_TEXTO:
        si, no = tot[q]
        tt = si + no
        etiquetas.append(PRESABER_CORTO[q])
        valores.append(_pct(no, tt))
        filas.append([PRESABER_TEXTO[q], _n(tt), _n(si), _n(no), _fp(_pct(si, tt)), _fp(_pct(no, tt))])
    tabla(doc, ['Pregunta', 'Respuestas', 'Aciertos (SI)', 'Errores (NO)', '% acierto', '% error'], filas,
          [6.2, 1.8, 2.2, 2.2, 2.3, 2.3], tam=8, sombrear=lambda f, c, v: _azul(v) if c == 5 else None)
    doc.add_paragraph()
    if sum(valores) > 0:
        _imagen(doc, barras_png(etiquetas, valores), 16)
        _parrafo(doc, 'Porcentaje de respuestas erradas (NO) por conducta (Pre saber).', tam=8.5, alin='c')
        doc.add_paragraph()
        _graficas_sino(doc, [(PRESABER_TEXTO[q], _pct(tot[q][0], sum(tot[q])), _pct(tot[q][1], sum(tot[q])))
                             for q in PRESABER_TEXTO])
    mayor = max(range(8), key=lambda i: valores[i])
    menor = min(range(8), key=lambda i: valores[i])
    if n_pres:
        _parrafo(doc,
                 'Mayor porcentaje de error: «%s» (%s). Menor porcentaje de error: «%s» (%s).'
                 % (etiquetas[mayor], _fp(valores[mayor]), etiquetas[menor], _fp(valores[menor])), alin='j')
    _placeholder(doc, 'Análisis de los resultados generales del Pre saber y recomendaciones')

    doc.add_heading('5.3 Aciertos y errores por organismo y pregunta', 2)
    _parrafo(doc, 'Se muestra el número de cuestionarios (n) y la cantidad y el porcentaje de aciertos (SI) y errores (NO) '
                  'de cada organismo o institución educativa. Mientras más oscuro el azul, mayor el porcentaje de error.', tam=9.5)
    for q, t in PRESABER_TEXTO.items():
        doc.add_heading(t, 3)
        filas = []
        for k in unidades_pres:
            si, no = datos['presaber'][k]['q'][q]
            tt = si + no
            if tt == 0:
                continue
            filas.append([_nombre(datos, k), _n(tt), _n(si), _n(no), _fp(_pct(si, tt)), _fp(_pct(no, tt))])
        if not filas:
            _parrafo(doc, 'Sin respuestas registradas.', tam=9)
            continue
        tabla(doc, ['Organismo / Institución educativa', 'n', 'Aciertos (SI)', 'Errores (NO)', '% acierto', '% error'], filas,
              [6.6, 1.2, 2.3, 2.3, 2.3, 2.3], ['l', 'c', 'c', 'c', 'c', 'c'], 8.5,
              lambda f, c, v: _azul(v) if c == 5 else None)
        _placeholder(doc, 'Análisis: ' + PRESABER_CORTO[q])
    doc.add_heading('5.4 Análisis general y recomendaciones del Pre saber', 2)
    _placeholder(doc, 'Introducción, conclusiones y recomendaciones del Departamento sobre el Pre saber')

    # ---------------- 6 Quiz servidores ----------------
    _salto(doc)
    doc.add_heading('6. Resultados del cuestionario Quiz a servidores públicos', 1)
    doc.add_heading('6.1 Preguntas del formulario', 2)
    for q, t in QUIZ_TEXTO.items():
        _parrafo(doc, '• ' + t, tam=9.5, despues=2)
    doc.add_heading('6.2 Tabulado general por pregunta', 2)
    gq = _tot_quiz(datos)
    for q in QUIZ_TEXTO:
        _bloque_quiz(doc, q, gq[q])
    doc.add_heading('6.3 Cuestionarios Quiz por organismo', 2)
    filas = [[_nombre(datos, k), _n(datos['quiz'][k]['n'])] for k in unidades_quiz]
    if filas:
        tabla(doc, ['Organismo / Institución educativa', 'Cuestionarios'], filas, [13.0, 4.0], ['l', 'c'], 8.5)
    doc.add_heading('6.4 Análisis y recomendaciones del Quiz', 2)
    _placeholder(doc, 'Análisis de los resultados del Quiz y recomendaciones')

    # ---------------- 7 Ciudadanos ----------------
    _salto(doc)
    doc.add_heading('7. Resultados del cuestionario a ciudadanos', 1)
    c = datos['ciud']
    _parrafo(doc, 'Ciudadanos orientados: %s.' % _n(c['n']))
    if c['cap'][0] + c['cap'][1]:
        _parrafo(doc, '%s de los ciudadanos manifestó haber recibido capacitación previa en la ley disciplinaria y %s '
                      'haber presentado alguna vez una queja disciplinaria.'
                 % (_fp(_pct(c['cap'][0], sum(c['cap']))), _fp(_pct(c['queja'][0], sum(c['queja'])))), alin='j')
    filas, etq, vals = [], [], []
    for i, t in CIUD_TEXTO.items():
        si, no = c['q'].get(i, [0, 0])
        tt = si + no
        filas.append([t, _n(si), _n(no), _fp(_pct(si, tt)), _fp(_pct(no, tt))])
        etq.append(CIUD_CORTO[i])
        vals.append(_pct(si, tt))
    tabla(doc, ['Pregunta', 'SI', 'NO', '% SI', '% NO'], filas,
          [9.8, 1.7, 1.7, 1.9, 1.9], ['l', 'c', 'c', 'c', 'c'], 8,
          lambda f, c, v: _azul(v) if c == 3 else None)
    if sum(vals) > 0:
        _imagen(doc, barras_png(etq, vals), 16)
        _parrafo(doc, 'Porcentaje de respuestas SI por pregunta (ciudadanos).', tam=8.5, alin='c')
        doc.add_paragraph()
        _graficas_sino(doc, [(CIUD_TEXTO[i], _pct(c['q'].get(i, [0, 0])[0], sum(c['q'].get(i, [0, 0]))),
                              _pct(c['q'].get(i, [0, 0])[1], sum(c['q'].get(i, [0, 0]))))
                             for i in CIUD_TEXTO])
    _placeholder(doc, 'Análisis del cuestionario de ciudadanos, conclusiones y recomendaciones')

    # ---------------- 8 a 9 (texto manual) ----------------
    _salto(doc)
    doc.add_heading('8. Preguntas e inquietudes en las jornadas de orientación', 1)
    _placeholder(doc, 'Preguntas de los asistentes y respuestas dadas en las jornadas')
    doc.add_heading('9. Conclusiones y recomendaciones', 1)
    _placeholder(doc, 'Conclusiones generales del informe y recomendaciones estratégicas')

    # ---------------- Anexos ----------------
    _salto(doc)
    doc.add_heading('Anexo N.º 1: Evidencia fotográfica', 1)
    _placeholder(doc, 'Inserte aquí las fotografías de las jornadas de orientación')

    _salto(doc)
    doc.add_heading('Anexo N.º 2: Resultados Pre saber por organismo', 1)
    for n, k in enumerate(unidades_pres, 1):
        u = datos['presaber'][k]
        doc.add_heading('%d. %s (n = %s)' % (n, _nombre(datos, k), _n(u['n'])),3)
        filas = []
        for q in PRESABER_TEXTO:
            si, no = u['q'][q]
            tt = si + no
            filas.append([PRESABER_TEXTO[q], _n(si), _n(no), _fp(_pct(si, tt)), _fp(_pct(no, tt))])
        tabla(doc, ['Pregunta', 'Aciertos (SI)', 'Errores (NO)', '% acierto', '% error'], filas,
              [7.6, 2.1, 2.1, 2.6, 2.6], tam=8,
              sombrear=lambda f, c, v: _azul(v) if c == 4 else None)

    _salto(doc)
    doc.add_heading('Anexo N.º 3: Quiz de servidores públicos por organismo', 1)
    for n, k in enumerate(unidades_quiz, 1):
        u = datos['quiz'][k]
        doc.add_heading('%d. %s (n = %s)' % (n, _nombre(datos, k), _n(u['n'])), 3)
        for q in QUIZ_TEXTO:
            _bloque_quiz(doc, q, u['p'][q], True)

    # tabla de contenido: lista visible de una vez (sin paginas); Word la reemplaza al actualizar el campo
    entradas = []
    for par in doc.paragraphs:
        est = par.style.name
        if est in ('Heading 1', 'Heading 2') and par.text.strip() and par.text.strip() != 'Tabla de contenido':
            entradas.append((1 if est == 'Heading 1' else 2, par.text.strip()))
    _toc_estatica(doc, toc_ancla, entradas)

    # actualizar campos (tabla de contenido) al abrir
    st = doc.settings.element
    uf = OxmlElement('w:updateFields')
    uf.set(qn('w:val'), 'true')
    st.append(uf)

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _bloque_quiz(doc, q, cnt, compacto=False):
    """Pregunta + tabla de opciones con % + torta a la derecha."""
    tot = sum(cnt)
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(6)
    p.paragraph_format.space_after = Pt(2)
    p.paragraph_format.keep_with_next = True
    r = p.add_run(QUIZ_TEXTO[q])
    r.bold = True
    r.font.size = Pt(9.5)
    if tot == 0:
        _parrafo(doc, 'Sin respuestas registradas.', tam=9)
        return
    ext = doc.add_table(rows=1, cols=2)
    ext.autofit = False
    ext.alignment = WD_TABLE_ALIGNMENT.CENTER
    izq, der = ext.rows[0].cells
    ext.columns[0].width = Cm(12.2)
    ext.columns[1].width = Cm(4.8)
    izq.width, der.width = Cm(12.2), Cm(4.8)
    # tabla de opciones (anidada)
    opciones = QUIZ_OPCIONES[q]
    t = izq.add_table(rows=1, cols=3)
    t.autofit = False
    _bordes(t)
    for i, e in enumerate(('', 'Opción', '%')):
        _celda(t.rows[0].cells[i], e, True, 'FFFFFF', 8, 'c' if i != 1 else 'l')
        _sombra(t.rows[0].cells[i], NAVY)
    for i in range(4):
        cells = t.add_row().cells
        _celda(cells[0], '', tam=8)
        _sombra(cells[0], _hex(PALETA[i]))
        txt = '%s) %s' % (LETRAS[i], opciones[i])
        _celda(cells[1], txt, False, None, 8)
        _celda(cells[2], _fp(_pct(cnt[i], tot), 1), False, None, 8, 'c')
    if cnt[4]:
        cells = t.add_row().cells
        _celda(cells[0], '', tam=8)
        _sombra(cells[0], _hex(PALETA[4]))
        _celda(cells[1], 'Otra respuesta', False, None, 8)
        _celda(cells[2], _fp(_pct(cnt[4], tot), 1), False, None, 8, 'c')
    _celda(t.add_row().cells[1], 'Total de respuestas: %s' % _n(tot), True, None, 8)
    for i, w in enumerate((0.5, 9.3, 1.7)):
        t.columns[i].width = Cm(w)
    for row in t.rows:
        for i, w in enumerate((0.5, 9.3, 1.7)):
            row.cells[i].width = Cm(w)
    # quitar el parrafo vacio inicial de la celda
    izq.paragraphs[0]._element.getparent().remove(izq.paragraphs[0]._element)
    izq.add_paragraph().paragraph_format.space_after = Pt(0)
    # torta
    der.text = ''
    pp = der.paragraphs[0]
    pp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    pp.add_run().add_picture(pie_png(cnt), width=Cm(3.6 if compacto else 4.0))
    doc.add_paragraph().paragraph_format.space_after = Pt(2)


def _tabla_quiz_organismo(doc, u):
    """Una tabla por organismo con el mismo estilo del Anexo 2:
    fila de pregunta completa y, debajo, cada opcion con su casilla de letra."""
    anchos = [0.9, 11.0, 2.7, 3.0]
    t = doc.add_table(rows=1, cols=4)
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    t.autofit = False
    _bordes(t)
    for i, e in enumerate(('', 'Pregunta / opción de respuesta', 'Respuestas', '% de respuestas')):
        _celda(t.rows[0].cells[i], e, True, 'FFFFFF', 8.5, 'l' if i == 1 else 'c')
        _sombra(t.rows[0].cells[i], NAVY)
    trPr = t.rows[0]._tr.get_or_add_trPr()
    h = OxmlElement('w:tblHeader')
    h.set(qn('w:val'), 'true')
    trPr.append(h)
    for q in QUIZ_TEXTO:
        cnt = u['p'][q]
        tot = sum(cnt)
        fila = t.add_row()
        c = fila.cells[0].merge(fila.cells[3])
        _celda(c, QUIZ_TEXTO[q], True, None, 8.5)
        _sombra(c, GRIS)
        for i in range(4):
            cs = t.add_row().cells
            _celda(cs[0], LETRAS[i], True, 'FFFFFF', 8.5, 'c')
            _sombra(cs[0], NAVY)
            _celda(cs[1], QUIZ_OPCIONES[q][i], False, None, 8)
            _celda(cs[2], _n(cnt[i]), False, None, 8, 'c')
            pct = _pct(cnt[i], tot)
            _celda(cs[3], _fp(pct), False, None, 8, 'c')
            fondo, txt = _azul(_fp(pct))
            _sombra(cs[3], fondo)
        if cnt[4]:
            cs = t.add_row().cells
            _celda(cs[0], '', False, None, 8)
            _celda(cs[1], 'Otra respuesta', False, None, 8)
            _celda(cs[2], _n(cnt[4]), False, None, 8, 'c')
            _celda(cs[3], _fp(_pct(cnt[4], tot)), False, None, 8, 'c')
    for row in t.rows:
        trPr = row._tr.get_or_add_trPr()
        cs_ = OxmlElement('w:cantSplit')
        cs_.set(qn('w:val'), 'true')
        trPr.append(cs_)
    for i, w in enumerate(anchos):
        t.columns[i].width = Cm(w)
    for row in t.rows:
        for i, cell in enumerate(row.cells):
            if i < 4:
                cell.width = Cm(anchos[i])
    doc.add_paragraph().paragraph_format.space_after = Pt(4)


def _tortas_quiz_organismo(doc, u):
    """Una torta por pregunta del Quiz para el organismo (4 por fila), con leyenda de colores."""
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(2)
    p.paragraph_format.space_after = Pt(2)
    r = p.add_run('Distribución de respuestas por pregunta:  ')
    r.font.size = Pt(8)
    for i, nombre in enumerate(LETRAS):
        c = PALETA[i]
        r = p.add_run('\u25a0 ')
        r.font.size = Pt(9)
        r.font.color.rgb = RGBColor(c[0], c[1], c[2])
        r = p.add_run('%s   ' % nombre)
        r.font.size = Pt(8)
    c = PALETA[4]
    r = p.add_run('\u25a0 ')
    r.font.size = Pt(9)
    r.font.color.rgb = RGBColor(c[0], c[1], c[2])
    r = p.add_run('otra respuesta')
    r.font.size = Pt(8)
    preguntas = list(QUIZ_TEXTO)
    t = doc.add_table(rows=0, cols=4)
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    t.autofit = False
    for ini in range(0, len(preguntas), 4):
        fila = t.add_row()
        trPr = fila._tr.get_or_add_trPr()
        cs_ = OxmlElement('w:cantSplit')
        cs_.set(qn('w:val'), 'true')
        trPr.append(cs_)
        for j in range(4):
            cel = fila.cells[j]
            cel.width = Cm(4.25)
            if ini + j >= len(preguntas):
                continue
            q = preguntas[ini + j]
            pp = cel.paragraphs[0]
            pp.alignment = WD_ALIGN_PARAGRAPH.CENTER
            pp.paragraph_format.space_after = Pt(0)
            pp.add_run().add_picture(pie_png(u['p'][q], 260), width=Cm(3.2))
            cp = cel.add_paragraph()
            cp.alignment = WD_ALIGN_PARAGRAPH.CENTER
            cp.paragraph_format.space_after = Pt(4)
            rr = cp.add_run(QUIZ_CORTO.get(q, q))
            rr.font.size = Pt(7.5)
    doc.add_paragraph().paragraph_format.space_after = Pt(4)


def _toc_estatica(doc, ancla, entradas):
    """Inserta la tabla de contenido como campo TOC con las entradas ya escritas."""
    if not entradas:
        return
    n = len(entradas)
    for i, (lvl, txt) in enumerate(entradas):
        p = ancla.insert_paragraph_before()
        p.paragraph_format.left_indent = Cm(0.7 * (lvl - 1))
        p.paragraph_format.space_after = Pt(2)
        if i == 0:
            r = p.add_run()
            a = OxmlElement('w:fldChar')
            a.set(qn('w:fldCharType'), 'begin')
            r._r.append(a)
            r2 = p.add_run()
            it = OxmlElement('w:instrText')
            it.set(qn('xml:space'), 'preserve')
            it.text = 'TOC \\o "1-2" \\h \\z \\u'
            r2._r.append(it)
            r3 = p.add_run()
            s = OxmlElement('w:fldChar')
            s.set(qn('w:fldCharType'), 'separate')
            r3._r.append(s)
        r = p.add_run(txt)
        r.bold = (lvl == 1)
        r.font.size = Pt(10.5 if lvl == 1 else 9.5)
        if i == n - 1:
            r4 = p.add_run()
            e = OxmlElement('w:fldChar')
            e.set(qn('w:fldCharType'), 'end')
            r4._r.append(e)
    ancla._element.getparent().remove(ancla._element)
