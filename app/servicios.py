"""Objetos únicos del proceso: almacén de correos, login Outlook y pool de sesiones."""

from .msal_session import DeviceLoginManager, MsalConfig, SessionStore
from .notificaciones import Programador
from .sesion import Pool

store: SessionStore | None = None
msal_cfg: MsalConfig | None = None
login_manager: DeviceLoginManager | None = None
pool: Pool | None = None
programador: Programador | None = None


def init(config, iniciar_pool: bool = True):
    global store, msal_cfg, login_manager, pool, programador
    store = SessionStore()
    msal_cfg = MsalConfig(config.MSAL_CLIENT_ID, config.MSAL_AUTHORITY, config.MSAL_SCOPES)
    login_manager = DeviceLoginManager(store, msal_cfg)
    pool = Pool(config.AGENDA_URL, config.SESIONES_DIR)
    programador = Programador()
    if iniciar_pool:
        pool.iniciar()
        programador.iniciar()   # reporte programado
    else:
        pool.recargar()
