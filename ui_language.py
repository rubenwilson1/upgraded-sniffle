"""Display strings only: never replace profile keys, commands, or on-air text."""
import json
from pathlib import Path

LANGUAGE_KEY='ui_language'
CHOICES=(('Español','es'),('English','en'),('Français','fr'))
CATALOG={
    'Idioma':('Language','Langue'),
    'Sistema':('System','Système'),
    'Configuración - Servicios Radio Broadcaster':('Settings - Servicios Radio Broadcaster','Paramètres - Servicios Radio Broadcaster'),
    '&Configuración':('&Settings','&Paramètres'),
    'Gestionar perfiles...':('Manage profiles…','Gérer les profils…'),
    'Ajustes de Audio, Dispositivos y Encoders...':('Audio, devices and encoders…','Audio, périphériques et encodeurs…'),
    'Categorías de configuración':('Settings categories','Catégories de paramètres'),
    'Apartados de Sistema':('System sections','Sections du système'),
    'Opciones de inicio y actualización':('Startup and updates','Démarrage et mises à jour'),
    'Reproductores':('Players','Lecteurs'),
    'Iniciar automáticamente con Windows':('Start automatically with Windows','Démarrer automatiquement avec Windows'),
    'Iniciar el programa minimizado':('Start the app minimized','Démarrer l’application réduite'),
    'Restaura la ventana desde la barra de tareas de Windows.':('Restore the window from the Windows taskbar.','Restaurez la fenêtre depuis la barre des tâches de Windows.'),
    'Iniciar automáticamente la lista principal al abrir el programa':('Play the main playlist automatically when the app opens','Lire automatiquement la liste principale à l’ouverture'),
    'Salto de Control+AvPág y Control+RePág':('Seek step for Control+Page Down and Control+Page Up','Pas de déplacement pour Ctrl+Page suivante et Ctrl+Page précédente'),
    'Salto de adelantar y retroceder (Ctrl+AvPág / Ctrl+RePág):':('Seek forward and backward (Ctrl+Page Down / Ctrl+Page Up):','Avancer et reculer (Ctrl+Page suivante / Ctrl+Page précédente) :'),
    '{number} segundo':('{number} second','{number} seconde'),
    '{number} segundos':('{number} seconds','{number} secondes'),
    'Activar canal de desarrollo (usuarios avanzados)':('Enable the development channel (advanced users)','Activer le canal de développement (utilisateurs avancés)'),
    'Recibir versiones experimentales que pueden contener errores':('Receive experimental builds that may contain bugs','Recevoir des versions expérimentales susceptibles de contenir des erreurs'),
    'Búsqueda automática de actualizaciones cada 24 horas.':('Checks for updates automatically every 24 hours.','Recherche automatiquement les mises à jour toutes les 24 heures.'),
    'Crear copia de seguridad...':('Create backup…','Créer une sauvegarde…'),
    'Restaurar copia de seguridad...':('Restore backup…','Restaurer une sauvegarde…'),
    'Configuración guardada correctamente':('Settings saved','Paramètres enregistrés'),
    'Servicios de Radio Broadcaster iniciando':('Starting Servicios de Radio Broadcaster','Démarrage de Servicios de Radio Broadcaster'),
    'Perfil en uso':('Profile in use','Profil utilisé'),
    'Este perfil ya está abierto o no se puede bloquear.':('This profile is already open or could not be locked.','Ce profil est déjà ouvert ou n’a pas pu être verrouillé.'),
    'Servicios Radio Broadcaster - Perfil: {profile}':('Servicios Radio Broadcaster - Profile: {profile}','Servicios Radio Broadcaster - Profil : {profile}'),
    'Principal':('Main','Principal'),
    'El idioma se aplica al volver a abrir este perfil.':('The language takes effect when you reopen this profile.','La langue s’applique à la réouverture de ce profil.'),
    'Traducción en curso. Algunos apartados y avisos siguen en español. No cambia tus pistas, horarios ni el audio de emisión.':(
        'Translation is in progress. Some sections and notices are still in Spanish. This does not change your tracks, schedules or broadcast audio.',
        'La traduction est en cours. Certaines sections et annonces restent en espagnol. Les pistes, les horaires et le son diffusé ne changent pas.'),
}
_active='es'


def normalize(value):
    return value if isinstance(value,str) and value in ('es','en','fr') else 'es'


def load_profile(path):
    """Apply only the chosen profile before creating widgets or announcing startup."""
    global _active
    try:
        data=json.loads(Path(path).read_text(encoding='utf-8-sig'))
        system=data.get('system') if isinstance(data,dict) else None
        _active=normalize(system.get(LANGUAGE_KEY)) if isinstance(system,dict) else 'es'
    except (OSError, ValueError):
        _active='es'
    return _active


def tr(source, **values):
    pair=CATALOG.get(source)
    translated=pair[0 if _active=='en' else 1] if _active!='es' and pair is not None else source
    return translated.format(**values) if values else translated


def add_language_selector(form,saved):
    from PySide6.QtWidgets import QComboBox,QLabel
    code_label=tr('Idioma')
    notice=tr('El idioma se aplica al volver a abrir este perfil.')
    box=QComboBox()
    box.setAccessibleName(code_label)
    box.setAccessibleDescription(notice)
    for title,code in CHOICES:
        box.addItem(title,code)
    box.setCurrentIndex(box.findData(normalize(saved)))
    label=QLabel('&'+code_label+':')
    label.setBuddy(box)
    form.addRow(label,box)
    help_text=QLabel(notice)
    help_text.setWordWrap(True)
    form.addRow(help_text)
    partial=QLabel(tr('Traducción en curso. Algunos apartados y avisos siguen en español. No cambia tus pistas, horarios ni el audio de emisión.'))
    partial.setWordWrap(True)
    form.addRow(partial)
    return box
