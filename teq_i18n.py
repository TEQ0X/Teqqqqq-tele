"""Offline UI translation for the TEQ panel.

The previous build translated every outgoing message and every button through
a network call to Google Translate.  That made the bot slow (one HTTP request
per message, more per button) and, whenever the endpoint was unreachable, the
language never changed at all.

This module keeps a small, versioned dictionary of the interface strings that
are actually shown to users.  Lookups are pure in-memory dict hits, so a
language switch is instant and never blocks the polling loop.
"""

from __future__ import annotations

LANGUAGES = ("en", "es", "fr", "pt", "de", "ja")

LANGUAGE_LABELS = (
    ("en", "🇺🇸 English"),
    ("es", "🇪🇸 Español"),
    ("fr", "🇫🇷 Français"),
    ("pt", "🇧🇷 Português"),
    ("de", "🇩🇪 Deutsch"),
    ("ja", "🇯🇵 日本語"),
)

# English source string -> {language: translation}
TABLE = {
    # ---------- main menu ----------
    "🚗 CPM1 Panel": {"es": "🚗 Panel CPM1", "fr": "🚗 Panneau CPM1", "pt": "🚗 Painel CPM1", "de": "🚗 CPM1-Panel", "ja": "🚗 CPM1 パネル"},
    "💎 CPM1 Account Shop": {"es": "💎 Tienda de cuentas CPM1", "fr": "💎 Boutique de comptes CPM1", "pt": "💎 Loja de contas CPM1", "de": "💎 CPM1-Konten-Shop", "ja": "💎 CPM1 アカウントショップ"},
    "🔑 Redeem Key": {"es": "🔑 Canjear clave", "fr": "🔑 Utiliser une clé", "pt": "🔑 Resgatar chave", "de": "🔑 Schlüssel einlösen", "ja": "🔑 キーを使う"},
    "💳 CPM1 Subscription Info": {"es": "💳 Info de suscripción CPM1", "fr": "💳 Infos abonnement CPM1", "pt": "💳 Info da assinatura CPM1", "de": "💳 CPM1-Abo-Info", "ja": "💳 CPM1 サブスク情報"},
    "🛒 Buy Source": {"es": "🛒 Comprar código", "fr": "🛒 Acheter le code", "pt": "🛒 Comprar código", "de": "🛒 Quellcode kaufen", "ja": "🛒 ソースを購入"},
    "👑 Owner Panel": {"es": "👑 Panel del dueño", "fr": "👑 Panneau propriétaire", "pt": "👑 Painel do dono", "de": "👑 Besitzer-Panel", "ja": "👑 オーナーパネル"},
    "🌐 Language": {"es": "🌐 Idioma", "fr": "🌐 Langue", "pt": "🌐 Idioma", "de": "🌐 Sprache", "ja": "🌐 言語"},
    "🌐 Select your language:": {"es": "🌐 Elige tu idioma:", "fr": "🌐 Choisissez votre langue :", "pt": "🌐 Escolha seu idioma:", "de": "🌐 Sprache auswählen:", "ja": "🌐 言語を選んでください:"},
    "✅ Language saved.": {"es": "✅ Idioma guardado.", "fr": "✅ Langue enregistrée.", "pt": "✅ Idioma salvo.", "de": "✅ Sprache gespeichert.", "ja": "✅ 言語を保存しました。"},
    "Unsupported language.": {"es": "Idioma no compatible.", "fr": "Langue non prise en charge.", "pt": "Idioma não suportado.", "de": "Sprache nicht unterstützt.", "ja": "対応していない言語です。"},

    # ---------- owner panel / settings ----------
    "📊 Statistics": {"es": "📊 Estadísticas", "fr": "📊 Statistiques", "pt": "📊 Estatísticas", "de": "📊 Statistiken", "ja": "📊 統計"},
    "⚙️ Settings": {"es": "⚙️ Ajustes", "fr": "⚙️ Paramètres", "pt": "⚙️ Configurações", "de": "⚙️ Einstellungen", "ja": "⚙️ 設定"},
    "💳 Subscriptions & Keys": {"es": "💳 Suscripciones y claves", "fr": "💳 Abonnements et clés", "pt": "💳 Assinaturas e chaves", "de": "💳 Abos & Schlüssel", "ja": "💳 サブスクとキー"},
    "📦 CPM1 ACCOUNTS PANEL": {"es": "📦 PANEL DE CUENTAS CPM1", "fr": "📦 PANNEAU DES COMPTES CPM1", "pt": "📦 PAINEL DE CONTAS CPM1", "de": "📦 CPM1-KONTEN-PANEL", "ja": "📦 CPM1 アカウントパネル"},
    "🔄 Refresh All": {"es": "🔄 Actualizar todo", "fr": "🔄 Tout actualiser", "pt": "🔄 Atualizar tudo", "de": "🔄 Alle aktualisieren", "ja": "🔄 すべて更新"},
    "🔙 Main Menu": {"es": "🔙 Menú principal", "fr": "🔙 Menu principal", "pt": "🔙 Menu principal", "de": "🔙 Hauptmenü", "ja": "🔙 メインメニュー"},
    "📢 Broadcast": {"es": "📢 Difusión", "fr": "📢 Diffusion", "pt": "📢 Transmissão", "de": "📢 Rundnachricht", "ja": "📢 一斉配信"},
    "🚫 Ban User": {"es": "🚫 Banear usuario", "fr": "🚫 Bannir", "pt": "🚫 Banir usuário", "de": "🚫 Sperren", "ja": "🚫 BANする"},
    "✅ Unban User": {"es": "✅ Desbanear", "fr": "✅ Débannir", "pt": "✅ Desbanir", "de": "✅ Entsperren", "ja": "✅ BAN解除"},
    "📝 /start Activity": {"es": "📝 Actividad /start", "fr": "📝 Activité /start", "pt": "📝 Atividade /start", "de": "📝 /start-Aktivität", "ja": "📝 /start 履歴"},
    "🛠️ Repair Mode": {"es": "🛠️ Modo reparación", "fr": "🛠️ Mode maintenance", "pt": "🛠️ Modo reparo", "de": "🛠️ Wartungsmodus", "ja": "🛠️ メンテモード"},
    "🔄 Update Info": {"es": "🔄 Info de versión", "fr": "🔄 Infos de version", "pt": "🔄 Info de versão", "de": "🔄 Update-Info", "ja": "🔄 更新情報"},
    "👥 Users": {"es": "👥 Usuarios", "fr": "👥 Utilisateurs", "pt": "👥 Usuários", "de": "👥 Nutzer", "ja": "👥 ユーザー"},
    "🆓 Free Access": {"es": "🆓 Acceso gratis", "fr": "🆓 Accès gratuit", "pt": "🆓 Acesso grátis", "de": "🆓 Gratis-Zugang", "ja": "🆓 無料アクセス"},
    "🔙 Owner Panel": {"es": "🔙 Panel del dueño", "fr": "🔙 Panneau propriétaire", "pt": "🔙 Painel do dono", "de": "🔙 Besitzer-Panel", "ja": "🔙 オーナーパネル"},
    "🧬 Auto-Clone": {"es": "🧬 Auto-clonar", "fr": "🧬 Auto-clonage", "pt": "🧬 Auto-clonar", "de": "🧬 Auto-Klon", "ja": "🧬 自動クローン"},
    "🟢 Turn ON": {"es": "🟢 Activar", "fr": "🟢 Activer", "pt": "🟢 Ativar", "de": "🟢 Einschalten", "ja": "🟢 ON にする"},
    "🔴 Turn OFF": {"es": "🔴 Desactivar", "fr": "🔴 Désactiver", "pt": "🔴 Desativar", "de": "🔴 Ausschalten", "ja": "🔴 OFF にする"},
    "🔁 Change Mode": {"es": "🔁 Cambiar modo", "fr": "🔁 Changer de mode", "pt": "🔁 Mudar modo", "de": "🔁 Modus wechseln", "ja": "🔁 モード変更"},
    "✏️ Set Target": {"es": "✏️ Configurar destino", "fr": "✏️ Définir la cible", "pt": "✏️ Definir destino", "de": "✏️ Ziel setzen", "ja": "✏️ 送信先を設定"},
    "⚡ Auto-Create Target": {"es": "⚡ Crear destino automático", "fr": "⚡ Créer la cible", "pt": "⚡ Criar destino automático", "de": "⚡ Ziel automatisch erstellen", "ja": "⚡ 送信先を自動作成"},
    "📜 Last Runs": {"es": "📜 Últimas ejecuciones", "fr": "📜 Dernières exécutions", "pt": "📜 Últimas execuções", "de": "📜 Letzte Läufe", "ja": "📜 実行履歴"},

    # ---------- cpm1 panel ----------
    "🔑 Log In (CPM1)": {"es": "🔑 Iniciar sesión (CPM1)", "fr": "🔑 Connexion (CPM1)", "pt": "🔑 Entrar (CPM1)", "de": "🔑 Anmelden (CPM1)", "ja": "🔑 ログイン (CPM1)"},
    "➕ Create Account (CPM1)": {"es": "➕ Crear cuenta (CPM1)", "fr": "➕ Créer un compte (CPM1)", "pt": "➕ Criar conta (CPM1)", "de": "➕ Konto erstellen (CPM1)", "ja": "➕ アカウント作成 (CPM1)"},
    "🔑 Log In": {"es": "🔑 Entrar", "fr": "🔑 Connexion", "pt": "🔑 Entrar", "de": "🔑 Anmelden", "ja": "🔑 ログイン"},
    "➕ Create Account": {"es": "➕ Crear cuenta", "fr": "➕ Créer un compte", "pt": "➕ Criar conta", "de": "➕ Konto erstellen", "ja": "➕ アカウント作成"},
    "🔙 Back": {"es": "🔙 Atrás", "fr": "🔙 Retour", "pt": "🔙 Voltar", "de": "🔙 Zurück", "ja": "🔙 戻る"},
    "🔄 Refresh Info": {"es": "🔄 Actualizar datos", "fr": "🔄 Actualiser", "pt": "🔄 Atualizar dados", "de": "🔄 Aktualisieren", "ja": "🔄 情報を更新"},
    "🚪 Sign out of CPM1": {"es": "🚪 Salir de CPM1", "fr": "🚪 Déconnexion CPM1", "pt": "🚪 Sair do CPM1", "de": "🚪 Abmelden", "ja": "🚪 ログアウト"},
    "🔙 Back to CPM1 Panel": {"es": "🔙 Volver al panel CPM1", "fr": "🔙 Retour au panneau CPM1", "pt": "🔙 Voltar ao painel CPM1", "de": "🔙 Zurück zum CPM1-Panel", "ja": "🔙 CPM1 パネルへ戻る"},
    "🔙 Back to CPM1 Account Menu": {"es": "🔙 Volver al menú CPM1", "fr": "🔙 Retour au menu CPM1", "pt": "🔙 Voltar ao menu CPM1", "de": "🔙 Zurück zum CPM1-Menü", "ja": "🔙 CPM1 メニューへ戻る"},
    "🔒 Subscribe to use these tools": {"es": "🔒 Suscríbete para usar estas herramientas", "fr": "🔒 Abonnez-vous pour utiliser ces outils", "pt": "🔒 Assine para usar estas ferramentas", "de": "🔒 Abo nötig für diese Tools", "ja": "🔒 これらの機能にはサブスクが必要です"},
    "👕 Unlock Clothes": {"es": "👕 Desbloquear ropa", "fr": "👕 Débloquer les vêtements", "pt": "👕 Desbloquear roupas", "de": "👕 Kleidung freischalten", "ja": "👕 服を解除"},
    "✉️ Change Email": {"es": "✉️ Cambiar correo", "fr": "✉️ Changer l'e-mail", "pt": "✉️ Alterar e-mail", "de": "✉️ E-Mail ändern", "ja": "✉️ メール変更"},
    "🔑 Change Password": {"es": "🔑 Cambiar contraseña", "fr": "🔑 Changer le mot de passe", "pt": "🔑 Alterar senha", "de": "🔑 Passwort ändern", "ja": "🔑 パスワード変更"},
    "💰 Add Money": {"es": "💰 Añadir dinero", "fr": "💰 Ajouter de l'argent", "pt": "💰 Adicionar dinheiro", "de": "💰 Geld hinzufügen", "ja": "💰 所持金を追加"},
    "🪙 Add Coins": {"es": "🪙 Añadir monedas", "fr": "🪙 Ajouter des pièces", "pt": "🪙 Adicionar moedas", "de": "🪙 Münzen hinzufügen", "ja": "🪙 コインを追加"},
    "👑 Ultimate Unlock": {"es": "👑 Desbloqueo total", "fr": "👑 Déblocage total", "pt": "👑 Desbloqueio total", "de": "👑 Alles freischalten", "ja": "👑 すべて解除"},

    # ---------- common notices ----------
    "❌ **You must login to CPM1 first!**": {"es": "❌ **Primero debes iniciar sesión en CPM1.**", "fr": "❌ **Connectez-vous d'abord à CPM1.**", "pt": "❌ **Primeiro entre no CPM1.**", "de": "❌ **Bitte zuerst bei CPM1 anmelden.**", "ja": "❌ **先に CPM1 へログインしてください。**"},
    "❌ **Session expired! Login again.**": {"es": "❌ **Sesión caducada. Inicia sesión de nuevo.**", "fr": "❌ **Session expirée. Reconnectez-vous.**", "pt": "❌ **Sessão expirada. Entre novamente.**", "de": "❌ **Sitzung abgelaufen. Bitte neu anmelden.**", "ja": "❌ **セッション切れ。再ログインしてください。**"},
    "❌ **CPM1 session expired. Please log in again.**": {"es": "❌ **Sesión de CPM1 caducada. Inicia sesión otra vez.**", "fr": "❌ **Session CPM1 expirée. Reconnectez-vous.**", "pt": "❌ **Sessão CPM1 expirada. Entre novamente.**", "de": "❌ **CPM1-Sitzung abgelaufen. Bitte neu anmelden.**", "ja": "❌ **CPM1 セッションが切れました。再ログインしてください。**"},
    "🔒 Redeem a key or buy a subscription to use this feature.": {"es": "🔒 Canjea una clave o compra una suscripción para usar esta función.", "fr": "🔒 Utilisez une clé ou achetez un abonnement pour cette fonction.", "pt": "🔒 Resgate uma chave ou compre uma assinatura para usar este recurso.", "de": "🔒 Schlüssel einlösen oder Abo kaufen, um dieses Feature zu nutzen.", "ja": "🔒 この機能にはキーまたはサブスクが必要です。"},

    "🔄 Refresh": {"es": "🔄 Actualizar", "fr": "🔄 Actualiser", "pt": "🔄 Atualizar", "de": "🔄 Aktualisieren", "ja": "🔄 更新"},
    # ---------- cpm1 tool buttons ----------
    "⚡ W16 Engine": {"es": "⚡ Motor W16", "fr": "⚡ Moteur W16", "pt": "⚡ Motor W16", "de": "⚡ W16-Motor", "ja": "⚡ W16 エンジン"},
    "📯 Horns": {"es": "📯 Bocinas", "fr": "📯 Klaxons", "pt": "📯 Buzinas", "de": "📯 Hupen", "ja": "📯 ホーン"},
    "⛽ Unlimited Fuel": {"es": "⛽ Combustible infinito", "fr": "⛽ Carburant infini", "pt": "⛽ Combustível infinito", "de": "⛽ Unendlich Sprit", "ja": "⛽ 燃料無限"},
    "🛡️ Disable Damage": {"es": "🛡️ Sin daños", "fr": "🛡️ Désactiver les dégâts", "pt": "🛡️ Desativar danos", "de": "🛡️ Kein Schaden", "ja": "🛡️ ダメージ無効"},
    "💨 Smoke": {"es": "💨 Humo", "fr": "💨 Fumée", "pt": "💨 Fumaça", "de": "💨 Rauch", "ja": "💨 スモーク"},
    "👑 King Rank": {"es": "👑 Rango rey", "fr": "👑 Rang roi", "pt": "👑 Rank rei", "de": "👑 König-Rang", "ja": "👑 キングランク"},
    "🔧 Fix Account": {"es": "🔧 Reparar cuenta", "fr": "🔧 Réparer le compte", "pt": "🔧 Corrigir conta", "de": "🔧 Konto reparieren", "ja": "🔧 アカウント修復"},
    "🎭 Unlock Animations": {"es": "🎭 Desbloquear animaciones", "fr": "🎭 Débloquer les animations", "pt": "🎭 Desbloquear animações", "de": "🎭 Animationen freischalten", "ja": "🎭 アニメ解除"},
    "🛞 Unlock Wheels": {"es": "🛞 Desbloquear rines", "fr": "🛞 Débloquer les jantes", "pt": "🛞 Desbloquear rodas", "de": "🛞 Felgen freischalten", "ja": "🛞 ホイール解除"},
    "🏠 Unlock Houses": {"es": "🏠 Desbloquear casas", "fr": "🏠 Débloquer les maisons", "pt": "🏠 Desbloquear casas", "de": "🏠 Häuser freischalten", "ja": "🏠 家を解除"},
    "🏆 Complete Levels": {"es": "🏆 Completar niveles", "fr": "🏆 Terminer les niveaux", "pt": "🏆 Completar níveis", "de": "🏆 Level abschließen", "ja": "🏆 レベル完了"},
    "✏️ Change Name": {"es": "✏️ Cambiar nombre", "fr": "✏️ Changer le nom", "pt": "✏️ Alterar nome", "de": "✏️ Name ändern", "ja": "✏️ 名前変更"},
    "🌈 Rainbow Name": {"es": "🌈 Nombre arcoíris", "fr": "🌈 Nom arc-en-ciel", "pt": "🌈 Nome arco-íris", "de": "🌈 Regenbogen-Name", "ja": "🌈 レインボー名"},
    "🆔 Rainbow ID": {"es": "🆔 ID arcoíris", "fr": "🆔 ID arc-en-ciel", "pt": "🆔 ID arco-íris", "de": "🆔 Regenbogen-ID", "ja": "🆔 レインボーID"},
    "✍️ Custom Name": {"es": "✍️ Nombre personalizado", "fr": "✍️ Nom personnalisé", "pt": "✍️ Nome personalizado", "de": "✍️ Eigener Name", "ja": "✍️ カスタム名"},
    "🪪 Custom ID": {"es": "🪪 ID personalizado", "fr": "🪪 ID personnalisé", "pt": "🪪 ID personalizado", "de": "🪪 Eigene ID", "ja": "🪪 カスタムID"},
    "🚘 Unlock One Car": {"es": "🚘 Desbloquear un coche", "fr": "🚘 Débloquer une voiture", "pt": "🚘 Desbloquear um carro", "de": "🚘 Ein Auto freischalten", "ja": "🚘 車を1台解除"},
    "🚘 Unlock All Cars": {"es": "🚘 Desbloquear todos", "fr": "🚘 Débloquer toutes", "pt": "🚘 Desbloquear todos", "de": "🚘 Alle Autos freischalten", "ja": "🚘 全車解除"},
    "🚙 Unlock W124": {"es": "🚙 Desbloquear W124", "fr": "🚙 Débloquer W124", "pt": "🚙 Desbloquear W124", "de": "🚙 W124 freischalten", "ja": "🚙 W124 解除"},
    "🚘 Unlock Camry": {"es": "🚘 Desbloquear Camry", "fr": "🚘 Débloquer Camry", "pt": "🚘 Desbloquear Camry", "de": "🚘 Camry freischalten", "ja": "🚘 カムリ解除"},
    "🚨 Siren All": {"es": "🚨 Sirena todas", "fr": "🚨 Sirène toutes", "pt": "🚨 Sirene todas", "de": "🚨 Sirene alle", "ja": "🚨 サイレン全部"},
    "🚨 Siren One": {"es": "🚨 Sirena uno", "fr": "🚨 Sirène une", "pt": "🚨 Sirene um", "de": "🚨 Sirene einzeln", "ja": "🚨 サイレン1台"},
    "🛞 Remove Front Bumper": {"es": "🛞 Quitar parachoques del.", "fr": "🛞 Retirer pare-chocs av.", "pt": "🛞 Remover para-choque diant.", "de": "🛞 Vordere Stange weg", "ja": "🛞 前バンパー除去"},
    "🛞 Remove Rear Bumper": {"es": "🛞 Quitar parachoques tras.", "fr": "🛞 Retirer pare-chocs arr.", "pt": "🛞 Remover para-choque tras.", "de": "🛞 Hintere Stange weg", "ja": "🛞 後バンパー除去"},
    "🛞 Remove Both Bumpers": {"es": "🛞 Quitar ambos", "fr": "🛞 Retirer les deux", "pt": "🛞 Remover ambos", "de": "🛞 Beide entfernen", "ja": "🛞 両方除去"},
    "🛞 Remove All Bumpers": {"es": "🛞 Quitar todos", "fr": "🛞 Retirer tous", "pt": "🛞 Remover todos", "de": "🛞 Alle entfernen", "ja": "🛞 全部除去"},
    "🎨 Transfer Vinyl": {"es": "🎨 Transferir vinilo", "fr": "🎨 Transférer vinyle", "pt": "🎨 Transferir vinil", "de": "🎨 Vinyl übertragen", "ja": "🎨 ビニール転送"},
    "🎨 Transfer All Vinyl": {"es": "🎨 Transferir todo", "fr": "🎨 Transférer tout", "pt": "🎨 Transferir tudo", "de": "🎨 Alles übertragen", "ja": "🎨 全部転送"},
    "🔢 Copy Plates": {"es": "🔢 Copiar placas", "fr": "🔢 Copier les plaques", "pt": "🔢 Copiar placas", "de": "🔢 Kennzeichen kopieren", "ja": "🔢 ナンバーコピー"},
    "📥 Inject Plates": {"es": "📥 Inyectar placas", "fr": "📥 Injecter les plaques", "pt": "📥 Injetar placas", "de": "📥 Kennzeichen einfügen", "ja": "📥 ナンバー注入"},
    "🚗 Clone One Car": {"es": "🚗 Clonar un coche", "fr": "🚗 Cloner une voiture", "pt": "🚗 Clonar um carro", "de": "🚗 Ein Auto klonen", "ja": "🚗 車を1台クローン"},
    "🚗 Clone All Cars": {"es": "🚗 Clonar todos", "fr": "🚗 Cloner toutes", "pt": "🚗 Clonar todos", "de": "🚗 Alle Autos klonen", "ja": "🚗 全車クローン"},
    "📦 Clone Account": {"es": "📦 Clonar cuenta", "fr": "📦 Cloner le compte", "pt": "📦 Clonar conta", "de": "📦 Konto klonen", "ja": "📦 アカウントクローン"},
    "📦 Bulk Clone": {"es": "📦 Clonación masiva", "fr": "📦 Clonage en masse", "pt": "📦 Clonagem em massa", "de": "📦 Massen-Klon", "ja": "📦 一括クローン"},

    # ---------- panel messages ----------
    "🚗 **CPM1 ACCOUNT**\nChoose whether to log in to an existing account or create a new one.": {"es": "🚗 **CUENTA CPM1**\nElige iniciar sesión o crear una cuenta nueva.", "fr": "🚗 **COMPTE CPM1**\nConnectez-vous ou créez un compte.", "pt": "🚗 **CONTA CPM1**\nEntre ou crie uma conta nova.", "de": "🚗 **CPM1-KONTO**\nAnmelden oder neues Konto erstellen.", "ja": "🚗 **CPM1 アカウント**\nログインか新規作成を選んでください。"},
    "🚗 **CPM1 ACCOUNT**\nChoose an account option:": {"es": "🚗 **CUENTA CPM1**\nElige una opción:", "fr": "🚗 **COMPTE CPM1**\nChoisissez une option :", "pt": "🚗 **CONTA CPM1**\nEscolha uma opção:", "de": "🚗 **CPM1-KONTO**\nOption wählen:", "ja": "🚗 **CPM1 アカウント**\n項目を選んでください:"},
}


def translate(text, target):
    """Translate one UI string. Exact match first, then line by line.

    Unknown strings are returned unchanged: the bot keeps working and never
    waits on a network request just to render a message.
    """
    if not text or not isinstance(text, str) or target in (None, "", "en"):
        return text
    hit = TABLE.get(text)
    if hit:
        return hit.get(target, text)
    if "\n" in text:
        changed = False
        out_lines = []
        for line in text.split("\n"):
            sub = TABLE.get(line)
            if sub:
                out_lines.append(sub.get(target, line))
                changed = True
            else:
                out_lines.append(line)
        return "\n".join(out_lines) if changed else text
    return text
