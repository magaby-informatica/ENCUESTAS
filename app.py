from flask import Flask, render_template, request, redirect, url_for, session, flash, jsonify, make_response
from db import get_connection
from datetime import date, datetime, timedelta
import functools
import uuid

app = Flask(__name__)
app.config.from_object('config.Config')

COOKIE_DISPOSITIVO = 'encuestass_device_id'
COOKIE_DURACION_DIAS = 365

# ---------------------------------------------------------
# Helpers
# ---------------------------------------------------------
def login_required(view):
    @functools.wraps(view)
    def wrapped(*args, **kwargs):
        if 'usuario_id' not in session and 'invitado_jornada_id' not in session:
            return redirect(url_for('login'))
        return view(*args, **kwargs)
    return wrapped

def admin_required(view):
    @functools.wraps(view)
    def wrapped(*args, **kwargs):
        if session.get('rol') != 1:
            flash('Acceso restringido a administradores')
            return redirect(url_for('menu'))
        return view(*args, **kwargs)
    return wrapped

def es_admin():
    return session.get('rol') == 1

def get_jornada_activa():
    if 'invitado_jornada_id' in session:
        jornada_id = session['invitado_jornada_id']
    else:
        jornada_id = session.get('jornada_id')
    if not jornada_id:
        return None
    conn = get_connection()
    with conn.cursor() as cur:
        cur.execute("SELECT * FROM jornadas WHERE ID_JORNADA=%s", (jornada_id,))
        jornada = cur.fetchone()
    conn.close()
    return jornada

def encuestas_de_jornada(jornada):
    """Devuelve lista de encuestas que PERTENECEN a la jornada
    (independiente de si están activas ahora mismo o no).
    Usado por el administrador para ver/gestionar todo el conjunto."""
    if not jornada:
        return []
    enc = []
    if jornada.get('ENC_QUIZ'):
        enc.append('quiz')
    if jornada.get('ENC_PRESABER'):
        enc.append('presaber')
    if jornada.get('ENC_CIUDADANOS'):
        enc.append('ciudadanos')
    return enc

def encuestas_activas_jornada(jornada):
    """Devuelve lista de encuestas que el INVITADO puede contestar
    AHORA MISMO. El administrador las prende/apaga en tiempo real
    desde la pantalla de Jornadas, sin importar cuáles pertenecen
    a la jornada en general."""
    if not jornada:
        return []
    enc = []
    if jornada.get('ENC_PRESABER_ACTIVA'):
        enc.append('presaber')
    if jornada.get('ENC_QUIZ_ACTIVA'):
        enc.append('quiz')
    if jornada.get('ENC_CIUDADANOS_ACTIVA'):
        enc.append('ciudadanos')
    return enc


def encuestas_respondidas_invitado():
    """Encuestas que el invitado ya contestó: las de esta sesión más las
    que ya tenía guardadas por su celular (si volvió a entrar)."""
    return {b['encuesta'] for b in session.get('mis_respuestas', [])} | set(session.get('respondidas_previas', []))


def encuestas_disponibles_invitado(jornada, respondidas):
    """Encuestas activas que el invitado puede contestar ahora. El Quiz
    no se abre hasta que el Presaber esté contestado (si la jornada lo incluye)."""
    disp = [e for e in encuestas_activas_jornada(jornada) if e not in respondidas]
    if 'presaber' in encuestas_de_jornada(jornada) and 'presaber' not in respondidas:
        disp = [e for e in disp if e != 'quiz']
    return disp

def primera_encuesta_url(jornada):
    """URL de la primera encuesta ACTIVA en este momento."""
    enc = encuestas_activas_jornada(jornada)
    if not enc:
        return url_for('menu')
    if enc[0] == 'quiz':
        return url_for('preguntas')
    if enc[0] == 'presaber':
        return url_for('presaber')
    return url_for('ciudadanos')


def url_de_encuesta(nombre):
    if nombre == 'quiz':
        return url_for('preguntas')
    if nombre == 'presaber':
        return url_for('presaber')
    return url_for('ciudadanos')


def guardar_snapshot_respuesta(nombre_encuesta, titulo, pares):
    """Guarda en sesión una copia legible de la encuesta recién
    respondida, para mostrarla luego en el resumen del invitado.
    `pares` es una lista de tuplas (pregunta, respuesta)."""
    snapshots = session.get('mis_respuestas', [])
    snapshots.append({'encuesta': nombre_encuesta, 'titulo': titulo, 'pares': pares})
    session['mis_respuestas'] = snapshots


def siguiente_paso_invitado(encuesta_recien_completada):
    """
    Tras guardar una encuesta como invitado:
    - Si quedan otras encuestas activas de la jornada sin responder,
      lo manda a la siguiente (con aviso) para completar el proceso.
    - Si ya completó todas las encuestas activas, cierra su sesión
      y lo regresa a la pantalla de PIN.
    - Antes de cerrar, vuelve a consultar la jornada en vivo: si el
      administrador activó una nueva encuesta mientras el invitado
      respondía otra, se le pide completarla también.
    Si no es invitado, devuelve None (sin acción especial).
    """
    if session.get('rol') != 0:
        return None

    token = session.get('device_token')
    id_jornada = session.get('invitado_jornada_id')
    if token and id_jornada:
        marcar_encuesta_respondida_dispositivo(token, id_jornada, encuesta_recien_completada)
    celular = session.get('celular')
    if celular and id_jornada:
        marcar_respondida_celular(celular, id_jornada, encuesta_recien_completada)

    pendientes = session.get('pendientes_jornada', [])
    if encuesta_recien_completada in pendientes:
        pendientes = [e for e in pendientes if e != encuesta_recien_completada]

    jornada_actual = get_jornada_activa()
    ya_respondidas = encuestas_respondidas_invitado() | {encuesta_recien_completada}

    if not pendientes:
        # Revisar si el admin activó alguna encuesta nueva mientras
        # el invitado estaba respondiendo (ej: activó Quiz a mitad
        # de la jornada). Solo se piden las que aún no respondió.
        pendientes = encuestas_disponibles_invitado(jornada_actual, ya_respondidas)

    session['pendientes_jornada'] = pendientes

    if pendientes:
        flash('✓ Encuesta guardada. Ahora complete la siguiente encuesta para terminar el proceso.')
        return redirect(url_de_encuesta(pendientes[0]))

    # No hay nada activo para responder ahora mismo. Antes de dar por
    # terminado el proceso, revisar si la jornada INCLUYE otras
    # encuestas que el admin simplemente no ha activado todavía.
    # Si es así, el invitado debe esperar, no ir al resumen final.
    incluidas = encuestas_de_jornada(jornada_actual)
    faltan_por_activar = [e for e in incluidas if e not in ya_respondidas]
    if faltan_por_activar:
        flash('✓ Encuesta guardada. Espera a que el administrador active la siguiente encuesta.')
        return redirect(url_for('menu'))

    flash('✓ Encuesta guardada correctamente. Ha completado todas las encuestas de esta jornada.')
    return redirect(url_for('resumen_invitado'))


def encuesta_bloqueada_para_invitado(nombre_encuesta, jornada):
    """True si un invitado NO debe poder acceder a esta encuesta
    en este momento (el admin no la ha activado todavía)."""
    if session.get('rol') != 0:
        return False  # el admin siempre puede entrar a probar/ver formularios
    activas = encuestas_activas_jornada(jornada)
    return nombre_encuesta not in activas


# ---------------------------------------------------------
# Control de dispositivo único por jornada
# (cookie persistente + registro en BD para permitir
#  reanudar si se cae el internet, pero bloquear reintentos
#  de jornadas ya completadas desde el mismo celular)
# ---------------------------------------------------------
def obtener_o_crear_device_token():
    """Lee la cookie de dispositivo si existe; si no, genera una nueva.
    Devuelve (token, es_nuevo)."""
    token = request.cookies.get(COOKIE_DISPOSITIVO)
    if token:
        return token, False
    return str(uuid.uuid4()), True


def consultar_dispositivo_jornada(token, id_jornada):
    """Devuelve el registro de dispositivos_jornada para este token+jornada, o None."""
    conn = get_connection()
    with conn.cursor() as cur:
        cur.execute(
            "SELECT * FROM dispositivos_jornada WHERE DISPOSITIVO_TOKEN=%s AND ID_JORNADA=%s",
            (token, id_jornada)
        )
        row = cur.fetchone()
    conn.close()
    return row


def registrar_dispositivo_jornada(token, id_jornada):
    """Crea el registro de seguimiento si no existe."""
    conn = get_connection()
    with conn.cursor() as cur:
        cur.execute(
            "SELECT ID FROM dispositivos_jornada WHERE DISPOSITIVO_TOKEN=%s AND ID_JORNADA=%s",
            (token, id_jornada)
        )
        if not cur.fetchone():
            cur.execute(
                "INSERT INTO dispositivos_jornada (DISPOSITIVO_TOKEN, ID_JORNADA, IP_REGISTRO) VALUES (%s,%s,%s)",
                (token, id_jornada, request.remote_addr)
            )
    conn.commit()
    conn.close()


def marcar_encuesta_respondida_dispositivo(token, id_jornada, nombre_encuesta):
    """Agrega la encuesta a la lista de respondidas de este dispositivo
    para esta jornada, y marca COMPLETADO si ya no quedan pendientes
    entre las encuestas que estaban activas."""
    conn = get_connection()
    with conn.cursor() as cur:
        cur.execute(
            "SELECT RESPONDIDAS FROM dispositivos_jornada WHERE DISPOSITIVO_TOKEN=%s AND ID_JORNADA=%s",
            (token, id_jornada)
        )
        row = cur.fetchone()
        respondidas = set(row['RESPONDIDAS'].split(',')) if row and row['RESPONDIDAS'] else set()
        respondidas.discard('')
        respondidas.add(nombre_encuesta)
        nuevas = ','.join(sorted(respondidas))

        cur.execute(
            "SELECT ENC_QUIZ_ACTIVA, ENC_PRESABER_ACTIVA, ENC_CIUDADANOS_ACTIVA FROM jornadas WHERE ID_JORNADA=%s",
            (id_jornada,)
        )
        jrow = cur.fetchone()
        activas = encuestas_activas_jornada(jrow) if jrow else []
        completado = True if activas and all(e in respondidas for e in activas) else False

        cur.execute(
            "UPDATE dispositivos_jornada SET RESPONDIDAS=%s, COMPLETADO=%s WHERE DISPOSITIVO_TOKEN=%s AND ID_JORNADA=%s",
            (nuevas, completado, token, id_jornada)
        )
    conn.commit()
    conn.close()
    return respondidas, bool(completado)


# ---------------------------------------------------------
# Avance por celular (la persona se identifica con su celular;
# la cookie del dispositivo queda solo para el monitoreo)
# ---------------------------------------------------------
_TABLAS_CELULAR_OK = False

def asegurar_tablas_celular():
    """Crea (una sola vez por proceso) la tabla de avance por celular y la
    columna CELULAR en dispositivos_jornada."""
    global _TABLAS_CELULAR_OK
    if _TABLAS_CELULAR_OK:
        return
    conn = get_connection()
    with conn.cursor() as cur:
        cur.execute("ALTER TABLE dispositivos_jornada ADD COLUMN IF NOT EXISTS CELULAR VARCHAR(15)")
        cur.execute(
            "CREATE TABLE IF NOT EXISTS avance_celular ("
            "ID SERIAL PRIMARY KEY, ID_JORNADA INT NOT NULL, CELULAR VARCHAR(15) NOT NULL, "
            "RESPONDIDAS VARCHAR(255) DEFAULT '', "
            "ULTIMA_ACTIVIDAD TIMESTAMP DEFAULT CURRENT_TIMESTAMP, "
            "UNIQUE (ID_JORNADA, CELULAR))"
        )
    conn.commit()
    conn.close()
    _TABLAS_CELULAR_OK = True


def normalizar_celular(valor):
    """Deja solo dígitos (quita espacios, guiones y +57). Devuelve un celular
    colombiano de 10 dígitos que empieza por 3, o None si no es válido."""
    d = ''.join(ch for ch in (valor or '') if ch.isdigit())
    if len(d) == 12 and d.startswith('57'):
        d = d[2:]
    if len(d) == 10 and d.startswith('3'):
        return d
    return None


def obtener_respondidas_celular(celular, id_jornada):
    """Conjunto de encuestas que este celular ya contestó en la jornada."""
    conn = get_connection()
    with conn.cursor() as cur:
        cur.execute("SELECT RESPONDIDAS FROM avance_celular WHERE ID_JORNADA=%s AND CELULAR=%s",
                    (id_jornada, celular))
        row = cur.fetchone()
    conn.close()
    r = set(row['RESPONDIDAS'].split(',')) if row and row['RESPONDIDAS'] else set()
    r.discard('')
    return r


def marcar_respondida_celular(celular, id_jornada, nombre_encuesta):
    """Suma la encuesta a lo que este celular ya contestó en la jornada."""
    r = obtener_respondidas_celular(celular, id_jornada)
    r.add(nombre_encuesta)
    conn = get_connection()
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO avance_celular (ID_JORNADA, CELULAR, RESPONDIDAS) VALUES (%s,%s,%s) "
            "ON CONFLICT (ID_JORNADA, CELULAR) DO UPDATE SET RESPONDIDAS=EXCLUDED.RESPONDIDAS, "
            "ULTIMA_ACTIVIDAD=CURRENT_TIMESTAMP",
            (id_jornada, celular, ','.join(sorted(r)))
        )
    conn.commit()
    conn.close()


# ---------------------------------------------------------
# LOGIN UNIFICADO
# ---------------------------------------------------------
@app.route('/', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        tipo = request.form.get('tipo')

        # --- Admin ---
        if tipo == 'admin':
            usuario = request.form.get('usuario', '')
            password = request.form.get('password', '')
            conn = get_connection()
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT * FROM usuarios WHERE USUARIO=%s AND PASSWORD=%s AND ESTADO=TRUE",
                    (usuario, password)
                )
                user = cur.fetchone()
            conn.close()
            if user:
                session['usuario_id'] = user['IDUSUARIO']
                session['usuario'] = user['USUARIO']
                session['rol'] = user['ROL']
                return redirect(url_for('menu'))
            flash('Usuario o contraseña incorrectos')

        # --- Invitado por PIN + celular ---
        elif tipo == 'pin':
            pin = request.form.get('pin', '').strip()
            celular = normalizar_celular(request.form.get('celular'))
            conn = get_connection()
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT * FROM jornadas WHERE PIN=%s AND ESTADO='ACTIVA'",
                    (pin,)
                )
                jornada = cur.fetchone()
            conn.close()

            if not jornada:
                flash('PIN incorrecto o jornada no activa')
                return render_template('login.html')

            if not celular:
                flash('Escribe un número de celular válido de 10 dígitos (ej: 3001234567).')
                return render_template('login.html')

            id_jornada = jornada['ID_JORNADA']
            token, es_nuevo = obtener_o_crear_device_token()

            enc_activas = encuestas_activas_jornada(jornada)
            if not enc_activas:
                flash('Aún no hay ninguna encuesta habilitada para esta jornada. Por favor espera a que el administrador la active.')
                return render_template('login.html')

            asegurar_tablas_celular()
            # Lo que esta persona ya contestó (por su celular, desde cualquier equipo)
            ya_respondidas = obtener_respondidas_celular(celular, id_jornada)

            registrar_dispositivo_jornada(token, id_jornada)
            conn = get_connection()
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE dispositivos_jornada SET CELULAR=%s, ULTIMA_ACTIVIDAD=CURRENT_TIMESTAMP "
                    "WHERE DISPOSITIVO_TOKEN=%s AND ID_JORNADA=%s",
                    (celular, token, id_jornada)
                )
            conn.commit()
            conn.close()

            pendientes = encuestas_disponibles_invitado(jornada, ya_respondidas)
            faltan_por_activar = [e for e in encuestas_de_jornada(jornada) if e not in ya_respondidas]

            def poner_cookie(resp):
                if es_nuevo:
                    resp.set_cookie(COOKIE_DISPOSITIVO, token,
                        max_age=COOKIE_DURACION_DIAS * 86400, httponly=True, samesite='Lax')
                return resp

            # Ya contestó todo lo que incluye la jornada: no hay nada más que hacer
            if not pendientes and not faltan_por_activar:
                flash('Ya completaste todas las encuestas de esta jornada. ¡Gracias por participar!')
                return poner_cookie(make_response(render_template('login.html')))

            session.clear()
            session['invitado_jornada_id'] = id_jornada
            session['usuario'] = 'Invitado'
            session['rol'] = 0
            session['jornada_nombre'] = jornada['NOMBRE']
            session['device_token'] = token
            session['celular'] = celular
            session['respondidas_previas'] = sorted(ya_respondidas)
            session['encuestas_jornada'] = enc_activas
            session['pendientes_jornada'] = pendientes

            if ya_respondidas:
                flash('Te reconocimos por tu celular. Continuando donde lo dejaste.')

            # Sin pendientes ahora: pantalla de espera (menu) hasta que el admin active la siguiente
            destino = url_de_encuesta(pendientes[0]) if pendientes else url_for('menu')
            return poner_cookie(make_response(redirect(destino)))

    return render_template('login.html')


@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('login'))


# ---------------------------------------------------------
# MENU (solo admin llega aquí; invitado va directo a encuesta)
# ---------------------------------------------------------
@app.route('/menu')
@login_required
def menu():
    jornada = get_jornada_activa()
    if session.get('rol') == 0:
        activas = encuestas_activas_jornada(jornada)
        ya_respondidas = encuestas_respondidas_invitado()
        pendientes_activas = encuestas_disponibles_invitado(jornada, ya_respondidas)

        # Si ya hay una encuesta activa que el invitado no ha respondido,
        # que la responda directamente (no debería llegar aquí normalmente,
        # pero por si acaso).
        if pendientes_activas:
            return redirect(url_de_encuesta(pendientes_activas[0]))

        if ya_respondidas and jornada:
            # Ya respondió al menos una encuesta y está esperando que el
            # admin active la siguiente: pantalla con auto-actualización.
            incluidas = encuestas_de_jornada(jornada)
            esperando = [e for e in incluidas if e not in ya_respondidas]
            return render_template('espera_activa.html',
                jornada_nombre=jornada['NOMBRE'], id_jornada=jornada['ID_JORNADA'],
                esperando=esperando)

        # Aún no ha respondido nada y no hay ninguna encuesta activa todavía.
        return render_template('espera_invitado.html', jornada=jornada, activas=activas)
    return render_template('menu.html', jornada=jornada, admin=es_admin())


@app.route('/api/encuestas_activas/<int:id_jornada>')
@login_required
def api_encuestas_activas(id_jornada):
    """Usado por la pantalla de espera del invitado (polling) para
    saber si el administrador ya activó la siguiente encuesta."""
    conn = get_connection()
    with conn.cursor() as cur:
        cur.execute("SELECT * FROM jornadas WHERE ID_JORNADA=%s", (id_jornada,))
        jornada = cur.fetchone()
    conn.close()
    activas = encuestas_activas_jornada(jornada) if jornada else []
    return jsonify({'activas': activas})


# ---------------------------------------------------------
# JORNADAS (solo admin)
# ---------------------------------------------------------
@app.route('/jornadas', methods=['GET', 'POST'])
@login_required
@admin_required
def jornadas():
    conn = get_connection()
    _asegurar_asistentes(conn)
    if request.method == 'POST':
        f = request.form
        campos_obligatorios = {
            'nombre': 'Nombre de la jornada',
            'fecha': 'Fecha',
            'lugar': 'Lugar',
            'direccion': 'Dirección',
            'responsable': 'Responsable',
            'meta_encuestados': 'Meta de encuestados',
            'pin': 'PIN de acceso',
            'organismo_id': 'Organismo / Dependencia',
        }
        faltantes = [etiqueta for campo, etiqueta in campos_obligatorios.items() if not f.get(campo, '').strip()]
        if faltantes:
            flash('Faltan campos obligatorios: ' + ', '.join(faltantes))
            conn.close()
            return redirect(url_for('jornadas'))

        nombre_org = None
        if f.get('organismo_id'):
            with conn.cursor() as cur:
                cur.execute("SELECT ORGANISMO FROM organismos WHERE ID_ORGANISMO=%s", (f.get('organismo_id'),))
                row = cur.fetchone()
                nombre_org = row['ORGANISMO'] if row else None
        nom_ie = None
        if f.get('institucion_educativa_id'):
            with conn.cursor() as cur:
                cur.execute("SELECT INSTITUCION_EDUCATIVA FROM directorio_ie WHERE ITEM=%s", (f.get('institucion_educativa_id'),))
                row = cur.fetchone()
                nom_ie = row['INSTITUCION_EDUCATIVA'] if row else None

        enc_ciudadanos = True if f.get('enc_ciudadanos') else False
        enc_quiz       = True if f.get('enc_quiz') else False
        enc_presaber   = True if f.get('enc_presaber') else False
        # Al menos una debe estar seleccionada
        if not (enc_ciudadanos or enc_quiz or enc_presaber):
            flash('Debes seleccionar al menos una encuesta')
            conn.close()
            return redirect(url_for('jornadas'))

        # TIPO_PUBLICO para compatibilidad
        if enc_ciudadanos and not enc_quiz and not enc_presaber:
            tipo_publico = 'CIUDADANO'
        else:
            tipo_publico = 'SERVIDOR'

        pin = f.get('pin', '').strip() or None
        with conn.cursor() as cur:
            cur.execute("""
                INSERT INTO jornadas
                (NOMBRE, FECHA, LUGAR, DIRECCION, RESPONSABLE, META_ENCUESTADOS, ASISTENTES,
                 TIPO_PUBLICO, ORGANISMO_ID, NOMBRE_ORGANISMO,
                 INSTITUCION_EDUCATIVA_ID, NOM_INS_EDUCATIVA, CREADO_POR, PIN,
                 ENC_CIUDADANOS, ENC_QUIZ, ENC_PRESABER,
                 ENC_CIUDADANOS_ACTIVA, ENC_QUIZ_ACTIVA, ENC_PRESABER_ACTIVA)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                RETURNING ID_JORNADA
            """, (
                f.get('nombre'), f.get('fecha'), f.get('lugar'), f.get('direccion'),
                f.get('responsable'), f.get('meta_encuestados') or 0,
                int(f.get('asistentes')) if (f.get('asistentes') or '').strip().isdigit() else None,
                tipo_publico,
                f.get('organismo_id') or None, nombre_org,
                f.get('institucion_educativa_id') or None, nom_ie,
                session['usuario'], pin,
                enc_ciudadanos, enc_quiz, enc_presaber,
                enc_ciudadanos, enc_quiz, enc_presaber
            ))
            nueva_id = cur.fetchone()['ID_JORNADA']
        conn.commit()
        session['jornada_id'] = nueva_id
        flash('Jornada creada y activada')
        conn.close()
        return redirect(url_for('jornadas'))

    with conn.cursor() as cur:
        cur.execute("SELECT * FROM organismos ORDER BY ORGANISMO")
        organismos_list = cur.fetchall()
        cur.execute("SELECT * FROM directorio_ie ORDER BY INSTITUCION_EDUCATIVA")
        instituciones = cur.fetchall()
        cur.execute("SELECT * FROM jornadas ORDER BY ID_JORNADA DESC")
        registros = cur.fetchall()
    conn.close()
    return render_template('jornadas.html',
        organismos=organismos_list, instituciones=instituciones,
        registros=registros, today=date.today().isoformat(),
        jornada_activa_id=session.get('jornada_id'))


@app.route('/jornadas/activar/<int:id_jornada>')
@login_required
@admin_required
def jornadas_activar(id_jornada):
    session['jornada_id'] = id_jornada
    flash('Jornada activada')
    return redirect(request.referrer or url_for('jornadas'))


@app.route('/jornadas/desactivar')
@login_required
@admin_required
def jornadas_desactivar():
    session.pop('jornada_id', None)
    flash('Jornada desactivada')
    return redirect(request.referrer or url_for('jornadas'))


@app.route('/jornadas/dispositivos')
@login_required
@admin_required
def dispositivos_jornada_activa():
    """Pantalla dedicada: solo los dispositivos que han ingresado a la
    jornada actualmente activa (session['jornada_id']), con opción de
    desbloquear o eliminar cada uno."""
    jornada = get_jornada_activa()
    dispositivos = []
    if jornada:
        conn = get_connection()
        with conn.cursor() as cur:
            cur.execute("ALTER TABLE dispositivos_jornada ADD COLUMN IF NOT EXISTS ALIAS VARCHAR(100)")
            cur.execute(
                "SELECT * FROM dispositivos_jornada WHERE ID_JORNADA=%s ORDER BY ULTIMA_ACTIVIDAD DESC",
                (jornada['ID_JORNADA'],)
            )
            dispositivos = cur.fetchall()
        conn.commit()
        conn.close()
    return render_template('dispositivos.html', jornada=jornada, dispositivos=dispositivos, admin=es_admin())


@app.route('/jornadas/<int:id_jornada>/dispositivo/<int:id_dispositivo>/renombrar', methods=['POST'])
@login_required
@admin_required
def jornadas_renombrar_dispositivo(id_jornada, id_dispositivo):
    """Guarda un nombre/etiqueta elegido por el admin para identificar
    el dispositivo (ej: 'Tablet recepción', 'Celular Juan')."""
    alias = request.form.get('alias', '').strip()[:100]
    conn = get_connection()
    with conn.cursor() as cur:
        cur.execute(
            "UPDATE dispositivos_jornada SET ALIAS=%s WHERE ID=%s AND ID_JORNADA=%s",
            (alias or None, id_dispositivo, id_jornada)
        )
    conn.commit()
    conn.close()
    flash('Nombre del dispositivo actualizado.')
    return redirect(url_for('dispositivos_jornada_activa'))


@app.route('/jornadas/<int:id_jornada>/dispositivo/<int:id_dispositivo>/desbloquear')
@login_required
@admin_required
def jornadas_desbloquear_dispositivo(id_jornada, id_dispositivo):
    """Permite al admin reiniciar el estado de un dispositivo específico
    para que pueda volver a contestar las encuestas de esta jornada
    (útil cuando se usa una sola tablet/celular para varias personas)."""
    asegurar_tablas_celular()
    conn = get_connection()
    with conn.cursor() as cur:
        cur.execute(
            "DELETE FROM avance_celular WHERE ID_JORNADA=%s AND CELULAR="
            "(SELECT CELULAR FROM dispositivos_jornada WHERE ID=%s AND ID_JORNADA=%s)",
            (id_jornada, id_dispositivo, id_jornada)
        )
        cur.execute(
            "UPDATE dispositivos_jornada SET RESPONDIDAS='', COMPLETADO=FALSE "
            "WHERE ID=%s AND ID_JORNADA=%s",
            (id_dispositivo, id_jornada)
        )
    conn.commit()
    conn.close()
    flash('Dispositivo desbloqueado. Puede volver a contestar las encuestas.')
    return redirect(url_for('dispositivos_jornada_activa'))


@app.route('/jornadas/<int:id_jornada>/dispositivo/<int:id_dispositivo>/eliminar')
@login_required
@admin_required
def jornadas_eliminar_dispositivo(id_jornada, id_dispositivo):
    """Elimina por completo el registro de seguimiento de un dispositivo
    en esta jornada (equivale a que nunca hubiera entrado)."""
    conn = get_connection()
    with conn.cursor() as cur:
        cur.execute(
            "DELETE FROM dispositivos_jornada WHERE ID=%s AND ID_JORNADA=%s",
            (id_dispositivo, id_jornada)
        )
    conn.commit()
    conn.close()
    flash('Registro del dispositivo eliminado.')
    return redirect(url_for('dispositivos_jornada_activa'))


@app.route('/jornadas/cerrar/<int:id_jornada>')
@login_required
@admin_required
def jornadas_cerrar(id_jornada):
    conn = get_connection()
    with conn.cursor() as cur:
        cur.execute("UPDATE jornadas SET ESTADO='CERRADA' WHERE ID_JORNADA=%s", (id_jornada,))
    conn.commit()
    conn.close()
    flash('Jornada cerrada')
    return redirect(url_for('jornadas'))


@app.route('/jornadas/<int:id_jornada>/toggle_encuesta/<string:nombre>')
@login_required
@admin_required
def jornadas_toggle_encuesta(id_jornada, nombre):
    """Prende/apaga en vivo el acceso del invitado a Quiz, Presaber
    o Ciudadanos, sin afectar cuáles encuestas pertenecen a la jornada."""
    columnas = {
        'quiz': 'ENC_QUIZ_ACTIVA',
        'presaber': 'ENC_PRESABER_ACTIVA',
        'ciudadanos': 'ENC_CIUDADANOS_ACTIVA',
    }
    if nombre not in columnas:
        flash('Encuesta no válida')
        return redirect(url_for('jornadas'))

    col = columnas[nombre]
    conn = get_connection()
    with conn.cursor() as cur:
        cur.execute(f"UPDATE jornadas SET {col} = NOT {col} WHERE ID_JORNADA=%s", (id_jornada,))
    conn.commit()
    conn.close()
    flash(f'Estado de {nombre.upper()} actualizado para los encuestadores')
    return redirect(request.referrer or url_for('jornadas'))


@app.route('/jornadas/informe')
@login_required
@admin_required
def jornadas_informe():
    from informe_jornadas import generar_informe_pdf
    sql = """SELECT j.id_jornada, j.nombre, j.fecha, j.estado,
           COALESCE(q.n,0) AS quiz, COALESCE(c.n,0) AS ciudadanos, COALESCE(p.n,0) AS presaber
    FROM jornadas j
    LEFT JOIN (SELECT id_jornada, COUNT(*) n FROM preguntas            GROUP BY 1) q ON q.id_jornada=j.id_jornada
    LEFT JOIN (SELECT id_jornada, COUNT(*) n FROM encuestas_ciudadanos GROUP BY 1) c ON c.id_jornada=j.id_jornada
    LEFT JOIN (SELECT id_jornada, COUNT(*) n FROM presaber             GROUP BY 1) p ON p.id_jornada=j.id_jornada
    ORDER BY j.fecha, j.id_jornada"""
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute(sql)
        filas = []
        for r in cur.fetchall():
            if hasattr(r, 'keys'):
                filas.append({str(k).lower(): r[k] for k in r.keys()})
            else:
                cols = [d[0].lower() for d in cur.description]
                filas.append(dict(zip(cols, r)))
    finally:
        conn.close()
    pdf = generar_informe_pdf(filas)
    resp = make_response(pdf)
    resp.headers['Content-Type'] = 'application/pdf'
    resp.headers['Content-Disposition'] = 'attachment; filename=informe_jornadas_%s.pdf' % date.today().strftime('%Y%m%d')
    return resp


@app.route('/jornadas/informe_organismos')
@login_required
@admin_required
def jornadas_informe_organismos():
    from informe_organismos import generar_informe_organismos_pdf
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("""SELECT id_jornada, nombre, fecha FROM jornadas ORDER BY fecha, id_jornada""")
        jornadas_ = [{str(k).lower(): r[k] for k in r.keys()} for r in cur.fetchall()]
        cur.execute("""SELECT id_jornada, nombre_organismo AS organismo, 'quiz' AS tipo, COUNT(*) AS n
                       FROM preguntas WHERE id_jornada IS NOT NULL GROUP BY 1, 2
                       UNION ALL
                       SELECT id_jornada, organismo, 'presaber', COUNT(*)
                       FROM presaber WHERE id_jornada IS NOT NULL GROUP BY 1, 2""")
        resp = [{str(k).lower(): r[k] for k in r.keys()} for r in cur.fetchall()]
    finally:
        conn.close()
    if request.args.get('formato') != 'pdf':
        from informe_organismos import generar_informe_organismos_html
        return generar_informe_organismos_html(resp, jornadas_, url_for('jornadas_informe_organismos', formato='pdf'))
    pdf = generar_informe_organismos_pdf(resp, jornadas_)
    r = make_response(pdf)
    r.headers['Content-Type'] = 'application/pdf'
    r.headers['Content-Disposition'] = 'attachment; filename=informe_organismos_%s.pdf' % date.today().strftime('%Y%m%d')
    return r


@app.route('/jornadas/informe_final')
@login_required
@admin_required
def jornadas_informe_final():
    from informe_word import cargar_datos, generar_informe_word
    anio = request.args.get('anio', type=int)
    conn = get_connection()
    try:
        datos = cargar_datos(conn, anio)
    finally:
        conn.close()
    doc = generar_informe_word(datos)
    r = make_response(doc)
    r.headers['Content-Type'] = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'
    r.headers['Content-Disposition'] = 'attachment; filename=informe_final_%s.docx' % (anio or 'todas_las_jornadas')
    return r


@app.route('/jornadas/informe_final_prueba')
@login_required
@admin_required
def jornadas_informe_final_prueba():
    """Version de prueba del informe final (barras SI/NO por pregunta, % de error,
    tortas por organismo). El informe final original no se toca."""
    from informe_word_prueba import cargar_datos, generar_informe_word
    anio = request.args.get('anio', type=int)
    conn = get_connection()
    try:
        datos = cargar_datos(conn, anio)
    finally:
        conn.close()
    doc = generar_informe_word(datos)
    r = make_response(doc)
    r.headers['Content-Type'] = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'
    r.headers['Content-Disposition'] = 'attachment; filename=prueba_informe_final_%s.docx' % (anio or 'todas_las_jornadas')
    return r


@app.route('/jornadas/<int:id_jornada>/asistentes', methods=['POST'])
@login_required
@admin_required
def jornadas_asistentes(id_jornada):
    txt = (request.form.get('asistentes') or '').strip()
    valor = int(txt) if txt.isdigit() else None
    conn = get_connection()
    _asegurar_asistentes(conn)
    with conn.cursor() as cur:
        cur.execute("UPDATE jornadas SET ASISTENTES=%s WHERE ID_JORNADA=%s", (valor, id_jornada))
    conn.commit()
    conn.close()
    flash('Cantidad de asistentes guardada')
    return redirect(url_for('jornadas'))


def _asegurar_asistentes(conn):
    """Crea la columna jornadas.asistentes si no existe."""
    try:
        with conn.cursor() as cur:
            cur.execute("ALTER TABLE jornadas ADD COLUMN IF NOT EXISTS asistentes INT")
        conn.commit()
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass


@app.route('/jornadas/<int:id_jornada>')
@login_required
@admin_required
def jornadas_detalle(id_jornada):
    conn = get_connection()
    with conn.cursor() as cur:
        cur.execute("SELECT * FROM jornadas WHERE ID_JORNADA=%s", (id_jornada,))
        jornada = cur.fetchone()
        cur.execute("SELECT COUNT(*) AS total FROM encuestas_ciudadanos WHERE ID_JORNADA=%s", (id_jornada,))
        total_ciudadanos = cur.fetchone()['total']
        cur.execute("SELECT COUNT(*) AS total FROM preguntas WHERE ID_JORNADA=%s", (id_jornada,))
        total_preguntas = cur.fetchone()['total']
        cur.execute("SELECT COUNT(*) AS total FROM presaber WHERE ID_JORNADA=%s", (id_jornada,))
        total_presaber = cur.fetchone()['total']
    conn.close()
    if not jornada:
        flash('Jornada no encontrada')
        return redirect(url_for('jornadas'))
    total_general = total_ciudadanos + total_preguntas + total_presaber
    meta = jornada.get('META_ENCUESTADOS') or 0
    porcentaje = round((total_general / meta) * 100, 1) if meta > 0 else None
    return render_template('jornada_detalle.html',
        jornada=jornada, total_ciudadanos=total_ciudadanos,
        total_preguntas=total_preguntas, total_presaber=total_presaber,
        total_general=total_general, porcentaje=porcentaje, admin=es_admin())


# ---------------------------------------------------------
# DASHBOARD DE JORNADA
# ---------------------------------------------------------
@app.route('/dashboard/<int:id_jornada>')
@login_required
@admin_required
def dashboard(id_jornada):
    conn = get_connection()
    with conn.cursor() as cur:
        # Info jornada
        cur.execute("SELECT * FROM jornadas WHERE ID_JORNADA=%s", (id_jornada,))
        jornada = cur.fetchone()
        if not jornada:
            conn.close()
            flash('Jornada no encontrada')
            return redirect(url_for('menu'))

        # ── TOTALES CORRECTOS ──
        # Presaber = persona única cuando hay Quiz+Presaber
        # Ciudadanos = persona única para jornadas ciudadanas
        cur.execute("SELECT COUNT(*) AS t FROM encuestas_ciudadanos WHERE ID_JORNADA=%s", (id_jornada,))
        total_ciudadanos = cur.fetchone()['t']
        cur.execute("SELECT COUNT(*) AS t FROM preguntas WHERE ID_JORNADA=%s", (id_jornada,))
        total_quiz = cur.fetchone()['t']
        cur.execute("SELECT COUNT(*) AS t FROM presaber WHERE ID_JORNADA=%s", (id_jornada,))
        total_presaber = cur.fetchone()['t']

        # Personas únicas: Presaber cuenta como persona cuando hay encuestas servidor
        # Ciudadanos cuenta cuando hay encuestas ciudadanas
        personas_servidor = total_presaber  # Presaber siempre primero → 1 persona
        personas_ciudadano = total_ciudadanos
        total_personas = personas_servidor + personas_ciudadano

        # ── DISTRIBUCIÓN POR ORGANISMO (quiz) ──
        cur.execute("""
            SELECT COALESCE(NOMBRE_ORGANISMO,'Sin organismo') AS org, COUNT(*) AS cnt
            FROM preguntas WHERE ID_JORNADA=%s
            GROUP BY NOMBRE_ORGANISMO ORDER BY cnt DESC
        """, (id_jornada,))
        dist_organismo_quiz = cur.fetchall()

        # ── DISTRIBUCIÓN POR ORGANISMO (presaber) ──
        cur.execute("""
            SELECT COALESCE(ORGANISMO,'Sin organismo') AS org, COUNT(*) AS cnt
            FROM presaber WHERE ID_JORNADA=%s
            GROUP BY ORGANISMO ORDER BY cnt DESC
        """, (id_jornada,))
        dist_organismo_presaber = cur.fetchall()

        # ── DISTRIBUCIÓN POR CARGO ──
        cur.execute("""
            SELECT COALESCE(UPPER(CARGO),'Sin cargo') AS cargo, COUNT(*) AS cnt
            FROM preguntas WHERE ID_JORNADA=%s AND CARGO IS NOT NULL AND CARGO!=''
            GROUP BY UPPER(CARGO) ORDER BY cnt DESC LIMIT 15
        """, (id_jornada,))
        dist_cargo_quiz = cur.fetchall()

        cur.execute("""
            SELECT COALESCE(UPPER(CARGO),'Sin cargo') AS cargo, COUNT(*) AS cnt
            FROM presaber WHERE ID_JORNADA=%s AND CARGO IS NOT NULL AND CARGO!=''
            GROUP BY UPPER(CARGO) ORDER BY cnt DESC LIMIT 15
        """, (id_jornada,))
        dist_cargo_presaber = cur.fetchall()

        # ── DISTRIBUCIÓN POR PROFESIÓN ──
        cur.execute("""
            SELECT COALESCE(UPPER(PROFESION),'Sin profesión') AS prof, COUNT(*) AS cnt
            FROM preguntas WHERE ID_JORNADA=%s AND PROFESION IS NOT NULL AND PROFESION!=''
            GROUP BY UPPER(PROFESION) ORDER BY cnt DESC LIMIT 15
        """, (id_jornada,))
        dist_prof_quiz = cur.fetchall()

        cur.execute("""
            SELECT COALESCE(UPPER(PROFESION),'Sin profesión') AS prof, COUNT(*) AS cnt
            FROM presaber WHERE ID_JORNADA=%s AND PROFESION IS NOT NULL AND PROFESION!=''
            GROUP BY UPPER(PROFESION) ORDER BY cnt DESC LIMIT 15
        """, (id_jornada,))
        dist_prof_presaber = cur.fetchall()

        # ── RESPUESTAS QUIZ (correctas = opción correcta por pregunta) ──
        CORRECTAS_QUIZ = {
            'P1': 'b) Preventiva, Correctiva',
            'P2': 'a) Verbal y Ordinario conforme a la Ley 2094 de 2021',
            'P3': 'c) Gravísimas, Graves y Leves',
            'P4': 'a) Servidores públicos, aunque se encuentren retirados del servicio',
            'P5': 'd) Todas las anteriores',
            'P6': 'a) Procuraduría General de la Nación, Personerías Municipales y Distritales',
            'P7': 'b) Tiene poder sancionatorio / No tiene poder sancionatorio',
            'P8': 'd) b y c son correctas.',
        }
        quiz_stats = {}
        if total_quiz > 0:
            for col, correcta in CORRECTAS_QUIZ.items():
                cur.execute(f"""
                    SELECT {col} AS resp, COUNT(*) AS cnt
                    FROM preguntas WHERE ID_JORNADA=%s AND {col} IS NOT NULL
                    GROUP BY {col}
                """, (id_jornada,))
                rows = cur.fetchall()
                total_resp = sum(r['cnt'] for r in rows)
                correctas = sum(r['cnt'] for r in rows if r['resp'] and correcta.lower() in r['resp'].lower())
                quiz_stats[col] = {
                    'correctas': correctas,
                    'incorrectas': total_resp - correctas,
                    'total': total_resp,
                    'pct': round(correctas / total_resp * 100, 1) if total_resp else 0
                }

        # ── RESULTADOS PRESABER (% SI / NO por conducta) ──
        PRESABER_LABELS = {
            'Q1': 'No tratar con respeto a las personas',
            'Q2': 'Solicitar dádivas o beneficios',
            'Q3': 'Ejecutar actos de violencia',
            'Q4': 'No dedicar el tiempo laboral',
            'Q5': 'Incumplir horario de trabajo',
            'Q6': 'Omitir respuesta a peticiones',
            'Q7': 'No acreditar requisitos del cargo',
            'Q8': 'No capacitarse en su área',
        }
        presaber_stats = {}
        if total_presaber > 0:
            for col, label in PRESABER_LABELS.items():
                cur.execute(f"""
                    SELECT {col} AS resp, COUNT(*) AS cnt
                    FROM presaber WHERE ID_JORNADA=%s AND {col} IS NOT NULL
                    GROUP BY {col}
                """, (id_jornada,))
                rows = cur.fetchall()
                total_r = sum(r['cnt'] for r in rows)
                si = sum(r['cnt'] for r in rows if r['resp'] == 'SI')
                no = sum(r['cnt'] for r in rows if r['resp'] == 'NO')
                presaber_stats[col] = {
                    'label': label,
                    'si': si, 'no': no, 'total': total_r,
                    'pct_si': round(si / total_r * 100, 1) if total_r else 0,
                    'pct_no': round(no / total_r * 100, 1) if total_r else 0,
                }

        # ── RESULTADOS CIUDADANOS ──
        CIUDADANOS_LABELS = {
            'Pregunta_1': 'Pregunta 1',
            'Pregunta_2': 'Pregunta 2',
            'Pregunta_3': 'Pregunta 3',
            'Pregunta_4': 'Pregunta 4',
            'Pregunta_5': 'Pregunta 5',
            'Pregunta_6': 'Pregunta 6',
            'Pregunta_7': 'Pregunta 7',
        }
        ciudadanos_stats = {}
        if total_ciudadanos > 0:
            for col, label in CIUDADANOS_LABELS.items():
                cur.execute(f"""
                    SELECT {col} AS resp, COUNT(*) AS cnt
                    FROM encuestas_ciudadanos WHERE ID_JORNADA=%s AND {col} IS NOT NULL
                    GROUP BY {col}
                """, (id_jornada,))
                rows = cur.fetchall()
                total_r = sum(r['cnt'] for r in rows)
                si = sum(r['cnt'] for r in rows if str(r['resp']).upper() in ('SI','1'))
                no = sum(r['cnt'] for r in rows if str(r['resp']).upper() in ('NO','0'))
                ciudadanos_stats[col] = {
                    'label': label,
                    'si': si, 'no': no, 'total': total_r,
                    'pct_si': round(si / total_r * 100, 1) if total_r else 0,
                    'pct_no': round(no / total_r * 100, 1) if total_r else 0,
                }

        # ── CAPACITACIÓN (quiz y presaber) ──
        cur.execute("""
            SELECT CAPACITACION_LEY_DISCIPLINARIA AS resp, COUNT(*) AS cnt
            FROM preguntas WHERE ID_JORNADA=%s AND CAPACITACION_LEY_DISCIPLINARIA IS NOT NULL
            GROUP BY CAPACITACION_LEY_DISCIPLINARIA
        """, (id_jornada,))
        cap_quiz = {r['resp']: r['cnt'] for r in cur.fetchall()}

        cur.execute("""
            SELECT CAPACITACION_LEY AS resp, COUNT(*) AS cnt
            FROM presaber WHERE ID_JORNADA=%s AND CAPACITACION_LEY IS NOT NULL
            GROUP BY CAPACITACION_LEY
        """, (id_jornada,))
        cap_presaber = {r['resp']: r['cnt'] for r in cur.fetchall()}

        # ── SERVIDOR PUBLICO ──
        cur.execute("""
            SELECT SERVIDOR_PUBLICO_PLANTA AS resp, COUNT(*) AS cnt
            FROM preguntas WHERE ID_JORNADA=%s AND SERVIDOR_PUBLICO_PLANTA IS NOT NULL
            GROUP BY SERVIDOR_PUBLICO_PLANTA
        """, (id_jornada,))
        servidor_quiz = {r['resp']: r['cnt'] for r in cur.fetchall()}

    conn.close()

    total_general = total_ciudadanos + total_quiz + total_presaber
    meta = jornada.get('META_ENCUESTADOS') or 0
    pct_meta = round(total_personas / meta * 100, 1) if meta > 0 else None

    return render_template('dashboard.html',
        jornada=jornada,
        admin=es_admin(),
        total_ciudadanos=total_ciudadanos,
        total_quiz=total_quiz,
        total_presaber=total_presaber,
        total_general=total_general,
        total_personas=total_personas,
        personas_servidor=personas_servidor,
        personas_ciudadano=personas_ciudadano,
        meta=meta,
        pct_meta=pct_meta,
        dist_organismo_quiz=dist_organismo_quiz,
        dist_organismo_presaber=dist_organismo_presaber,
        dist_cargo_quiz=dist_cargo_quiz,
        dist_cargo_presaber=dist_cargo_presaber,
        dist_prof_quiz=dist_prof_quiz,
        dist_prof_presaber=dist_prof_presaber,
        quiz_stats=quiz_stats,
        presaber_stats=presaber_stats,
        ciudadanos_stats=ciudadanos_stats,
        cap_quiz=cap_quiz,
        cap_presaber=cap_presaber,
        servidor_quiz=servidor_quiz,
    )


# ---------------------------------------------------------
# API organismo → educacion
# ---------------------------------------------------------
@app.route('/api/organismo_es_educacion/<int:id_organismo>')
@login_required
def api_organismo_es_educacion(id_organismo):
    conn = get_connection()
    with conn.cursor() as cur:
        cur.execute("SELECT ORGANISMO FROM organismos WHERE ID_ORGANISMO=%s", (id_organismo,))
        row = cur.fetchone()
    conn.close()
    es_educacion = bool(row and row['ORGANISMO'] and
                        row['ORGANISMO'].strip().upper() == 'SECRETARIA DE EDUCACION')
    return jsonify({'es_educacion': es_educacion})


# ---------------------------------------------------------
# API sugerencias de Cargo y Profesión
# ---------------------------------------------------------
@app.route('/api/sugerencias')
@login_required
def api_sugerencias():
    conn = get_connection()
    with conn.cursor() as cur:
        # Cargos de preguntas y presaber
        cur.execute("""
            SELECT DISTINCT UPPER(CARGO) AS val FROM preguntas WHERE CARGO IS NOT NULL AND CARGO != ''
            UNION
            SELECT DISTINCT UPPER(CARGO) FROM presaber WHERE CARGO IS NOT NULL AND CARGO != ''
            ORDER BY val
        """)
        cargos = [r['val'] for r in cur.fetchall()]
        # Profesiones de preguntas y presaber
        cur.execute("""
            SELECT DISTINCT UPPER(PROFESION) AS val FROM preguntas WHERE PROFESION IS NOT NULL AND PROFESION != ''
            UNION
            SELECT DISTINCT UPPER(PROFESION) FROM presaber WHERE PROFESION IS NOT NULL AND PROFESION != ''
            ORDER BY val
        """)
        profesiones = [r['val'] for r in cur.fetchall()]
        # Estudios de ciudadanos
        cur.execute("""
            SELECT DISTINCT UPPER(ESTUDIOS) AS val FROM encuestas_ciudadanos
            WHERE ESTUDIOS IS NOT NULL AND ESTUDIOS != ''
            ORDER BY val
        """)
        estudios = [r['val'] for r in cur.fetchall()]
        # Ocupaciones de ciudadanos
        cur.execute("""
            SELECT DISTINCT UPPER(OCUPACION) AS val FROM encuestas_ciudadanos
            WHERE OCUPACION IS NOT NULL AND OCUPACION != ''
            ORDER BY val
        """)
        ocupaciones = [r['val'] for r in cur.fetchall()]
    conn.close()
    return jsonify({
        'cargos': cargos,
        'profesiones': profesiones,
        'estudios': estudios,
        'ocupaciones': ocupaciones
    })


@app.route('/resumen_invitado')
@login_required
def resumen_invitado():
    if session.get('rol') != 0:
        return redirect(url_for('menu'))
    respuestas = session.get('mis_respuestas', [])
    jornada_nombre = session.get('jornada_nombre', 'la jornada')
    return render_template('resumen_invitado.html',
        respuestas=respuestas, jornada_nombre=jornada_nombre)


@app.route('/finalizar_invitado')
def finalizar_invitado():
    """Cierra la sesión del invitado tras ver su resumen."""
    session.clear()
    flash('Gracias por participar. ¡Hasta pronto!')
    return redirect(url_for('login'))


# ---------------------------------------------------------
# ENCUESTA CIUDADANOS
# ---------------------------------------------------------
@app.route('/ciudadanos', methods=['GET', 'POST'])
@login_required
def ciudadanos():
    jornada = get_jornada_activa()
    encuestas = encuestas_de_jornada(jornada)

    if encuesta_bloqueada_para_invitado('ciudadanos', jornada):
        flash('Esta encuesta aún no ha sido habilitada por el administrador.')
        return redirect(url_for('menu'))

    if request.method == 'POST':
        f = request.form
        id_jornada = jornada['ID_JORNADA'] if jornada else (int(f.get('id_jornada')) if (f.get('id_jornada') or '').isdigit() else None)
        conn = get_connection()
        with conn.cursor() as cur:
            cur.execute("""
                INSERT INTO encuestas_ciudadanos
                (USUARIO, FECHA, ESTUDIOS, OCUPACION,
                 "Pregunta_1", "Pregunta_2", "Pregunta_3", "Pregunta_4",
                 "Pregunta_5", "Pregunta_6", "Pregunta_7", ID_JORNADA)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """, (
                session['usuario'], f.get('fecha', date.today()),
                f.get('estudios'), f.get('ocupacion'),
                f.get('pregunta_1'), f.get('pregunta_2'),
                f.get('pregunta_3'), f.get('pregunta_4'),
                f.get('pregunta_5'), f.get('pregunta_6'),
                f.get('pregunta_7'), id_jornada
            ))
        conn.commit()
        conn.close()
        guardar_snapshot_respuesta('ciudadanos', 'Encuesta Ciudadanos', [
            ('Fecha', f.get('fecha', date.today())),
            ('Estudios', f.get('estudios')),
            ('Ocupación', f.get('ocupacion')),
            ('Pregunta 1', f.get('pregunta_1')),
            ('Pregunta 2', f.get('pregunta_2')),
            ('Pregunta 3', f.get('pregunta_3')),
            ('Pregunta 4', f.get('pregunta_4')),
            ('Pregunta 5', f.get('pregunta_5')),
            ('Pregunta 6', f.get('pregunta_6')),
            ('Pregunta 7', f.get('pregunta_7')),
        ])
        flash('✓ Encuesta guardada.')
        salida = siguiente_paso_invitado('ciudadanos')
        if salida:
            return salida
        return redirect(url_for('ciudadanos'))

    conn = get_connection()
    with conn.cursor() as cur:
        cur.execute("SELECT * FROM jornadas WHERE ESTADO='ACTIVA' ORDER BY FECHA DESC")
        jornadas_disponibles = cur.fetchall()
    conn.close()
    return render_template('ciudadanos.html',
        today=date.today().isoformat(), jornada=jornada,
        jornadas_disponibles=jornadas_disponibles,
        admin=es_admin(), encuestas=encuestas)


# =========================================================
# LISTAS DE RESPUESTAS POR JORNADA (quiz y presaber)
# =========================================================
_LST_PRESABER_TEXTO = {
    'Q1': 'No tratar con respeto, imparcialidad y rectitud a las personas con quienes tenga relación por razón del servicio',
    'Q2': 'Solicitar directa o indirectamente dádivas, agasajos, regalos, favores o cualquier otra clase de beneficio',
    'Q3': 'Ejecutar actos de violencia contra superiores, subalternos o compañeros de trabajo, demás servidores públicos o injuriarlos o calumniarlos',
    'Q4': 'No dedicar la totalidad del tiempo reglamentario de trabajo al desempeño de las funciones encomendadas, salvo las excepciones legales',
    'Q5': 'Incumplir con el horario de trabajo establecido por la Alcaldía Distrital de Santiago de Cali',
    'Q6': 'Omitir, retardar o no suministrar debida y oportuna respuesta a las peticiones respetuosas de los particulares o a solicitudes de las autoridades',
    'Q7': 'No acreditar los requisitos exigidos por la ley para la posesión y el desempeño del cargo',
    'Q8': 'No capacitarse y actualizarse en el área donde desempeña su función',
}
_LST_PRESABER_CORTO = {
    'Q1': 'No tratar con respeto', 'Q2': 'Solicitar dádivas', 'Q3': 'Actos de violencia',
    'Q4': 'No dedicar el tiempo laboral', 'Q5': 'Incumplir el horario', 'Q6': 'Omitir respuesta a peticiones',
    'Q7': 'No acreditar requisitos del cargo', 'Q8': 'No capacitarse',
}
_LST_QUIZ_TEXTO = {
    'P1': '¿Qué funciones adelanta el Departamento Administrativo de Control Disciplinario Interno de Instrucción?',
    'P2': '¿Mediante qué procedimientos se puede adelantar la acción disciplinaria?',
    'P3': 'Las faltas disciplinarias se clasifican en:',
    'P4': '¿Quiénes son sujetos disciplinables?',
    'P5': '¿Cuáles son medios de prueba en la acción disciplinaria?',
    'P6': '¿Quiénes ejercen la acción disciplinaria?',
    'P7': 'Una diferencia entre Control Disciplinario Interno de Instrucción y Control Interno:',
    'P8': 'El Auto Inhibitorio que profiera el Departamento Administrativo de Control Disciplinario:',
}
_LST_QUIZ_NOMBRE = {
    'P1': 'Funciones del Departamento', 'P2': 'Procedimientos disciplinarios', 'P3': 'Clasificación de las faltas',
    'P4': 'Sujetos disciplinables', 'P5': 'Medios de prueba', 'P6': 'Quiénes ejercen la acción',
    'P7': 'Control Disciplinario vs Control Interno', 'P8': 'Auto inhibitorio',
}

_LST_QUIZ = {
    'titulo': 'Respuestas - Encuesta Ley Disciplinaria',
    'endpoint': 'preguntas_lista',
    'tabla': 'preguntas',
    'flag': 'ENC_QUIZ',
    'orden': 'ID_RESPUESTA',
    'modo': 'letra',
    'info': [('Fecha', 'FECHA'), ('Usuario', 'USUARIO'), ('Organismo', 'NOMBRE_ORGANISMO'),
             ('Institución Ed.', 'NOM_INS_EDUCATIVA'), ('Cargo', 'CARGO'), ('Profesión', 'PROFESION'),
             ('Capacitación', 'CAPACITACION_LEY_DISCIPLINARIA')],
    'preguntas': [('P%d' % i, _LST_QUIZ_NOMBRE['P%d' % i], _LST_QUIZ_TEXTO['P%d' % i]) for i in range(1, 9)],
}

_LST_PRESABER = {
    'titulo': 'Respuestas - Encuesta Presaber',
    'endpoint': 'presaber_lista',
    'tabla': 'presaber',
    'flag': 'ENC_PRESABER',
    'orden': 'ID_RESPUESTA',
    'modo': 'texto',
    'info': [('Año', 'ANIO'), ('Mes', 'MES'), ('Fecha', 'FECHA'), ('Usuario', 'USUARIO'), ('Organismo', 'ORGANISMO'),
             ('Institución', 'INSTITUCION_EDUCATIVA'), ('Cargo', 'CARGO'), ('Profesión', 'PROFESION'),
             ('Capacitación', 'CAPACITACION_LEY'), ('Cuántas', 'CUANTAS')],
    'preguntas': [('Q%d' % i, _LST_PRESABER_CORTO['Q%d' % i], _LST_PRESABER_TEXTO['Q%d' % i]) for i in range(1, 9)],
}


def _lista_respuestas(cfg):
    """Lista de jornadas de una encuesta y, al elegir una, sus respuestas en orden de ingreso."""
    sel = (request.args.get('jornada') or '').strip()
    tabla, flag, orden = cfg['tabla'], cfg['flag'], cfg['orden']
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(f"""
                SELECT j.ID_JORNADA, j.NOMBRE, j.FECHA, j.ESTADO,
                       j.ID_JORNADA AS NUM_JORNADA,
                       COUNT(t.ID_JORNADA) AS TOTAL
                FROM jornadas j
                LEFT JOIN {tabla} t ON t.ID_JORNADA = j.ID_JORNADA
                GROUP BY j.ID_JORNADA, j.NOMBRE, j.FECHA, j.ESTADO, j.{flag}
                HAVING COUNT(t.ID_JORNADA) > 0
                ORDER BY j.ID_JORNADA DESC
            """)
            jornadas = cur.fetchall()
            cur.execute(f"SELECT COUNT(*) AS T FROM {tabla} WHERE ID_JORNADA IS NULL")
            total_sin = cur.fetchone()['T']

            if not sel:
                return render_template('respuestas_jornada.html', cfg=cfg, vista='lista',
                                       jornadas=jornadas, total_sin=total_sin)

            if sel == 'sin':
                cur.execute(f"SELECT t.* FROM {tabla} t WHERE t.ID_JORNADA IS NULL ORDER BY t.{orden} ASC")
                jornada_sel = {'NUM_JORNADA': '-', 'NOMBRE': 'Sin jornada asignada'}
            else:
                if not sel.isdigit():
                    return redirect(url_for(cfg['endpoint']))
                jornada_sel = next((j for j in jornadas if str(j['ID_JORNADA']) == sel), None)
                if jornada_sel is None:
                    return redirect(url_for(cfg['endpoint']))
                cur.execute(f"SELECT t.* FROM {tabla} t WHERE t.ID_JORNADA = %s ORDER BY t.{orden} ASC", (int(sel),))
            registros = cur.fetchall()
    finally:
        conn.close()
    return render_template('respuestas_jornada.html', cfg=cfg, vista='detalle',
                           jornada=jornada_sel, registros=registros)



# Títulos de las preguntas de la encuesta de ciudadanos: (título corto, texto completo)
CIUDADANOS_PREGUNTAS = [
    ('¿Ha recibido capacitación en la Ley Disciplinaria - Queja disciplinaria?',
     '¿Ha recibido capacitación en la Ley Disciplinaria - Queja disciplinaria?'),
    ('¿Alguna vez ha presentado una queja disciplinaria?',
     '¿Alguna vez ha presentado una queja disciplinaria?'),
    ('Competencia de Control Disciplinario Interno (planta central)',
     '¿El Departamento Administrativo de Control Disciplinario Interno se encarga de ejercer la acción disciplinaria a los servidores públicos de la planta central de la alcaldía de Santiago de Cali?'),
    ('Queja por escrito o verbal con datos completos',
     '¿La queja debe presentarse mediante escrito o verbalmente, suministrando datos completos, con relación clara y detallada de la posible falta disciplinaria del servidor público, precisando fecha y lugar de ocurrencia, así como el presunto responsable?'),
    ('Queja anónima con hechos concretos y pruebas',
     '¿Se puede presentar una queja de forma anónima, cuando se refiera a hechos concretos, de posible ocurrencia, con autor determinado o determinable, y se suministren pruebas que permitan adelantar la actuación de oficio?'),
    ('Desistir de una queja ya radicada',
     '¿Después de haber radicado una queja disciplinaria puedo desistir de ella?'),
    ('Trato displicente o autoritario como falta disciplinaria',
     'El servidor público que se dirija al usuario de forma displicente, con desdén o con tono fuerte, de tal forma que pareciera que lo estuviera regañando o queriendo demostrar con su tono de voz mucha autoridad. ¿Estará incurriendo en una falta disciplinaria?'),
]


@app.route('/ciudadanos/lista')
@login_required
@admin_required
def ciudadanos_lista():
    sel = (request.args.get('jornada') or '').strip()
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            # Lista de jornadas, numeradas 1, 2, 3... por orden de creación
            cur.execute("""
                SELECT j.ID_JORNADA, j.NOMBRE, j.FECHA, j.ESTADO,
                       j.ID_JORNADA AS NUM_JORNADA,
                       COUNT(ec.ID_ENCUESTA) AS TOTAL
                FROM jornadas j
                LEFT JOIN encuestas_ciudadanos ec ON ec.ID_JORNADA = j.ID_JORNADA
                GROUP BY j.ID_JORNADA, j.NOMBRE, j.FECHA, j.ESTADO, j.ENC_CIUDADANOS
                HAVING COUNT(ec.ID_ENCUESTA) > 0
                ORDER BY j.ID_JORNADA DESC
            """)
            jornadas = cur.fetchall()
            cur.execute("SELECT COUNT(*) AS T FROM encuestas_ciudadanos WHERE ID_JORNADA IS NULL")
            total_sin = cur.fetchone()['T']

            if not sel:
                return render_template('ciudadanos_lista.html', modo='lista',
                                       jornadas=jornadas, total_sin=total_sin)

            # Respuestas de una jornada, en orden de ingreso
            if sel == 'sin':
                cur.execute("""
                    SELECT ec.* FROM encuestas_ciudadanos ec
                    WHERE ec.ID_JORNADA IS NULL
                    ORDER BY ec.FECHA ASC, ec.ctid ASC
                """)
                jornada_sel = {'NUM_JORNADA': '-', 'NOMBRE': 'Sin jornada asignada', 'FECHA': None, 'ESTADO': None}
            else:
                if not sel.isdigit():
                    return redirect(url_for('ciudadanos_lista'))
                cur.execute("""
                    SELECT ec.* FROM encuestas_ciudadanos ec
                    WHERE ec.ID_JORNADA = %s
                    ORDER BY ec.FECHA ASC, ec.ctid ASC
                """, (int(sel),))
                jornada_sel = next((j for j in jornadas if str(j['ID_JORNADA']) == sel), None)
                if jornada_sel is None:
                    return redirect(url_for('ciudadanos_lista'))
            registros = cur.fetchall()
    finally:
        conn.close()
    return render_template('ciudadanos_lista.html', modo='detalle',
                           jornada=jornada_sel, registros=registros,
                           preguntas=CIUDADANOS_PREGUNTAS)


# ---------------------------------------------------------
# ENCUESTA QUIZ
# ---------------------------------------------------------
@app.route('/preguntas', methods=['GET', 'POST'])
@login_required
def preguntas():
    conn = get_connection()
    jornada = get_jornada_activa()
    encuestas = encuestas_de_jornada(jornada)

    if encuesta_bloqueada_para_invitado('quiz', jornada):
        conn.close()
        flash('Esta encuesta aún no ha sido habilitada por el administrador.')
        return redirect(url_for('menu'))

    # El invitado debe contestar primero el Presaber
    if (session.get('rol') == 0 and 'presaber' in encuestas_de_jornada(jornada)
            and 'presaber' not in encuestas_respondidas_invitado()):
        conn.close()
        flash('Primero debes completar el Presaber.')
        if 'presaber' in encuestas_activas_jornada(jornada):
            return redirect(url_for('presaber'))
        return redirect(url_for('menu'))

    if request.method == 'POST':
        f = request.form
        id_jornada = jornada['ID_JORNADA'] if jornada else (int(f.get('id_jornada')) if (f.get('id_jornada') or '').isdigit() else None)
        with conn.cursor() as cur:
            nombre_org = None
            if f.get('organismo_p'):
                cur.execute("SELECT ORGANISMO FROM organismos WHERE ID_ORGANISMO=%s", (f.get('organismo_p'),))
                row = cur.fetchone()
                nombre_org = row['ORGANISMO'] if row else None
            nom_ie = None
            if f.get('institucion_educativa'):
                cur.execute("SELECT INSTITUCION_EDUCATIVA FROM directorio_ie WHERE ITEM=%s", (f.get('institucion_educativa'),))
                row = cur.fetchone()
                nom_ie = row['INSTITUCION_EDUCATIVA'] if row else None
            cur.execute("""
                INSERT INTO preguntas
                (USUARIO, FECHA, SERVIDOR_PUBLICO_PLANTA, CARGO, PROFESION,
                 ORGANISMO_P, NOMBRE_ORGANISMO, INSTITUCION_EDUCATIVA, NOM_INS_EDUCATIVA,
                 CAPACITACION_LEY_DISCIPLINARIA, P1, P2, P3, P4, P5, P6, P7, P8, ID_JORNADA)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            """, (
                session['usuario'], f.get('fecha', date.today()),
                f.get('servidor_publico'), f.get('cargo'), f.get('profesion'),
                f.get('organismo_p') or None, nombre_org,
                f.get('institucion_educativa') or None, nom_ie,
                f.get('capacitacion'),
                f.get('p1'), f.get('p2'), f.get('p3'), f.get('p4'),
                f.get('p5'), f.get('p6'), f.get('p7'), f.get('p8'),
                id_jornada
            ))
        conn.commit()
        conn.close()
        guardar_snapshot_respuesta('quiz', 'Quiz — Ley Disciplinaria', [
            ('Fecha', f.get('fecha', date.today())),
            ('Cargo', f.get('cargo')),
            ('Profesión', f.get('profesion')),
            ('¿Servidor público de planta?', f.get('servidor_publico')),
            ('¿Recibió capacitación?', f.get('capacitacion')),
            ('Pregunta 1', f.get('p1')),
            ('Pregunta 2', f.get('p2')),
            ('Pregunta 3', f.get('p3')),
            ('Pregunta 4', f.get('p4')),
            ('Pregunta 5', f.get('p5')),
            ('Pregunta 6', f.get('p6')),
            ('Pregunta 7', f.get('p7')),
            ('Pregunta 8', f.get('p8')),
        ])
        flash('✓ Encuesta guardada.')
        salida = siguiente_paso_invitado('quiz')
        if salida:
            return salida
        return redirect(url_for('preguntas'))

    with conn.cursor() as cur:
        cur.execute("SELECT * FROM organismos ORDER BY ORGANISMO")
        organismos = cur.fetchall()
        cur.execute("SELECT * FROM directorio_ie ORDER BY INSTITUCION_EDUCATIVA")
        instituciones = cur.fetchall()
    conn.close()
    return render_template('preguntas.html',
        organismos=organismos, instituciones=instituciones,
        today=date.today().isoformat(), jornada=jornada,
        admin=es_admin(), encuestas=encuestas)


@app.route('/preguntas/lista')
@login_required
@admin_required
def preguntas_lista():
    return _lista_respuestas(_LST_QUIZ)


# ---------------------------------------------------------
# ENCUESTA PRESABER
# ---------------------------------------------------------
@app.route('/presaber', methods=['GET', 'POST'])
@login_required
def presaber():
    conn = get_connection()
    jornada = get_jornada_activa()
    encuestas = encuestas_de_jornada(jornada)

    if encuesta_bloqueada_para_invitado('presaber', jornada):
        conn.close()
        flash('Esta encuesta aún no ha sido habilitada por el administrador.')
        return redirect(url_for('menu'))

    if request.method == 'POST':
        f = request.form
        id_jornada = jornada['ID_JORNADA'] if jornada else (int(f.get('id_jornada')) if (f.get('id_jornada') or '').isdigit() else None)
        with conn.cursor() as cur:
            cur.execute("""
                INSERT INTO presaber
                (USUARIO, FECHA, SERVIDOR_PUBLICO_PLANTA, CARGO, PROFESION,
                 ORGANISMO, INSTITUCION_EDUCATIVA, CAPACITACION_LEY, CUANTAS,
                 Q1, Q2, Q3, Q4, Q5, Q6, Q7, Q8, ANIO, MES, ID_JORNADA)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            """, (
                session['usuario'], f.get('fecha', date.today()),
                f.get('servidor_publico'), f.get('cargo'), f.get('profesion'),
                f.get('organismo'), f.get('institucion_educativa'),
                f.get('capacitacion'), f.get('cuantas') or None,
                f.get('q1'), f.get('q2'), f.get('q3'), f.get('q4'),
                f.get('q5'), f.get('q6'), f.get('q7'), f.get('q8'),
                date.today().year, date.today().strftime('%B'),
                id_jornada
            ))
        conn.commit()
        conn.close()
        guardar_snapshot_respuesta('presaber', 'Presaber', [
            ('Fecha', f.get('fecha', date.today())),
            ('Cargo', f.get('cargo')),
            ('Profesión', f.get('profesion')),
            ('Organismo', f.get('organismo')),
            ('¿Servidor público de planta?', f.get('servidor_publico')),
            ('¿Recibió capacitación?', f.get('capacitacion')),
            ('¿Cuántas capacitaciones?', f.get('cuantas')),
            ('1. No tratar con respeto', f.get('q1')),
            ('2. Solicitar dádivas/beneficios', f.get('q2')),
            ('3. Actos de violencia', f.get('q3')),
            ('4. No dedicar el tiempo laboral', f.get('q4')),
            ('5. Incumplir horario de trabajo', f.get('q5')),
            ('6. Omitir respuesta a peticiones', f.get('q6')),
            ('7. No acreditar requisitos del cargo', f.get('q7')),
            ('8. No capacitarse en su área', f.get('q8')),
        ])
        flash('✓ Encuesta guardada.')
        salida = siguiente_paso_invitado('presaber')
        if salida:
            return salida
        return redirect(url_for('presaber'))

    with conn.cursor() as cur:
        cur.execute("SELECT * FROM organismos ORDER BY ORGANISMO")
        organismos = cur.fetchall()
        cur.execute("SELECT * FROM directorio_ie ORDER BY INSTITUCION_EDUCATIVA")
        instituciones = cur.fetchall()
    conn.close()
    return render_template('presaber.html',
        organismos=organismos, instituciones=instituciones,
        today=date.today().isoformat(), jornada=jornada,
        admin=es_admin(), encuestas=encuestas)


@app.route('/presaber/lista')
@login_required
@admin_required
def presaber_lista():
    return _lista_respuestas(_LST_PRESABER)


# ---------------------------------------------------------
# ADMIN: ORGANISMOS, DIRECTORIO IE, USUARIOS
# ---------------------------------------------------------
@app.route('/organismos', methods=['GET', 'POST'])
@login_required
@admin_required
def organismos():
    conn = get_connection()
    if request.method == 'POST':
        with conn.cursor() as cur:
            cur.execute("INSERT INTO organismos (ORGANISMO) VALUES (%s)", (request.form['organismo'],))
        conn.commit()
    with conn.cursor() as cur:
        cur.execute("SELECT * FROM organismos ORDER BY ORGANISMO")
        registros = cur.fetchall()
    conn.close()
    return render_template('organismos.html', registros=registros)


@app.route('/organismos/eliminar/<int:id_organismo>')
@login_required
@admin_required
def organismos_eliminar(id_organismo):
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM organismos WHERE ID_ORGANISMO=%s", (id_organismo,))
        conn.commit()
        flash('Organismo eliminado')
    except Exception:
        conn.rollback()
        flash('No se puede eliminar: este organismo ya tiene encuestas registradas.')
    finally:
        conn.close()
    return redirect(url_for('organismos'))


@app.route('/directorio', methods=['GET', 'POST'])
@login_required
@admin_required
def directorio():
    conn = get_connection()
    if request.method == 'POST':
        with conn.cursor() as cur:
            cur.execute("INSERT INTO directorio_ie (INSTITUCION_EDUCATIVA) VALUES (%s)", (request.form['institucion'],))
        conn.commit()
    with conn.cursor() as cur:
        cur.execute("SELECT * FROM directorio_ie ORDER BY INSTITUCION_EDUCATIVA")
        registros = cur.fetchall()
    conn.close()
    return render_template('directorio.html', registros=registros)


@app.route('/directorio/eliminar/<int:item>')
@login_required
@admin_required
def directorio_eliminar(item):
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM directorio_ie WHERE ITEM=%s", (item,))
        conn.commit()
        flash('Institución educativa eliminada')
    except Exception:
        conn.rollback()
        flash('No se puede eliminar: esta institución ya tiene encuestas registradas.')
    finally:
        conn.close()
    return redirect(url_for('directorio'))


@app.route('/usuarios', methods=['GET', 'POST'])
@login_required
@admin_required
def usuarios():
    conn = get_connection()
    if request.method == 'POST':
        f = request.form
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO usuarios (USUARIO, PASSWORD, ROL, ESTADO) VALUES (%s,%s,%s,%s)",
                (f['usuario'], f['password'], f['rol'], True)
            )
        conn.commit()
    with conn.cursor() as cur:
        cur.execute("""
            SELECT u.*, r.ROL AS NOMBRE_ROL FROM usuarios u
            JOIN roles r ON u.ROL = r.IDROL ORDER BY u.USUARIO
        """)
        registros = cur.fetchall()
        cur.execute("SELECT * FROM roles")
        roles = cur.fetchall()
    conn.close()
    return render_template('usuarios.html', registros=registros, roles=roles)


@app.route('/usuarios/toggle/<int:idusuario>')
@login_required
@admin_required
def usuarios_toggle(idusuario):
    conn = get_connection()
    with conn.cursor() as cur:
        cur.execute("UPDATE usuarios SET ESTADO = NOT ESTADO WHERE IDUSUARIO=%s", (idusuario,))
    conn.commit()
    conn.close()
    return redirect(url_for('usuarios'))


@app.route('/usuarios/editar/<int:idusuario>', methods=['POST'])
@login_required
@admin_required
def usuarios_editar(idusuario):
    conn = get_connection()
    f = request.form
    with conn.cursor() as cur:
        if f.get('password'):
            cur.execute(
                "UPDATE usuarios SET USUARIO=%s, PASSWORD=%s, ROL=%s WHERE IDUSUARIO=%s",
                (f['usuario'], f['password'], f['rol'], idusuario)
            )
        else:
            cur.execute(
                "UPDATE usuarios SET USUARIO=%s, ROL=%s WHERE IDUSUARIO=%s",
                (f['usuario'], f['rol'], idusuario)
            )
    conn.commit()
    conn.close()
    flash('Usuario actualizado correctamente')
    return redirect(url_for('usuarios'))


@app.route('/usuarios/eliminar/<int:idusuario>')
@login_required
@admin_required
def usuarios_eliminar(idusuario):
    if idusuario == session.get('usuario_id'):
        flash('No puedes eliminar tu propio usuario')
        return redirect(url_for('usuarios'))
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM usuarios WHERE IDUSUARIO=%s", (idusuario,))
        conn.commit()
        flash('Usuario eliminado')
    except Exception:
        conn.rollback()
        flash('No se puede eliminar: este usuario tiene encuestas registradas a su nombre.')
    finally:
        conn.close()
    return redirect(url_for('usuarios'))


if __name__ == '__main__':
    app.run(debug=True, host='0.0.0.0', port=5000)
