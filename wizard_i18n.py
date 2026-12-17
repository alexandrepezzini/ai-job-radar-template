"""Local web wizard copy and shared setup schedule labels."""

from i18n import STRINGS, WIZARD_SECURITY_STRINGS
from provisioning_strings import PROVISIONING_STRINGS
from setup_wizard import GEMINI_SETUP_STRINGS

LOCALE_OPTIONS = {"en-US": "English (US)", "pt-BR": "Português (BR)", "es-MX": "Español (MX)"}
HTML_LANG = {"en-US": "en", "pt-BR": "pt-BR", "es-MX": "es-MX"}
_SHARED_KEYS = """
title warn step_tpl pct_tpl s1 cv cv_opt h_cv gr h_gr s2 preset p_auto p_sup p_swe p_sec p_gen
roles geo h_geo freq utc win_s win_e h_win s3 chan c_tg c_em next2 next3 prev save saving help credits
""".split()

SCHEDULE_FREQUENCY_NAMES = {
    "en-US": {"4x": "Four times daily", "12x": STRINGS["en-US"]["f12"]},
    "pt-BR": {"4x": "Quatro vezes por dia", "12x": STRINGS["pt-BR"]["f12"]},
    "es-MX": {"4x": "Cuatro veces al día", "12x": STRINGS["es-MX"]["f12"]},
}

# Keep each row together so that additions cannot omit one of the supported locales.
_COPY = {
    "suggest_titles": ("Suggest more job titles", "Sugerir mais cargos", "Sugerir más puestos"),
    "add_role_title": ("Add", "Adicionar", "Añadir"),
    "review_uploads": (
        "Review redacted uploads", "Revisar arquivos com dados removidos", "Revisar archivos con datos ocultos",
    ),
    "review_cv": ("Redacted résumé", "Currículo com dados removidos", "Currículum con datos ocultos"),
    "review_growth": (
        "Redacted growth notes", "Notas de crescimento com dados removidos", "Notas de desarrollo con datos ocultos",
    ),
    "review_help": (
        "This preview runs locally. Remove any remaining personal details before continuing. "
        "Edits are checked again on save.",
        "A prévia é feita localmente. Remova qualquer dado pessoal restante antes de continuar. "
        "As alterações são verificadas novamente ao salvar.",
        "La vista previa se genera localmente. Elimina los datos personales que queden antes de continuar. "
        "Los cambios se revisan de nuevo al guardar.",
    ),
    "review_stale": (
        "The upload selection or saved résumé changed. Review the current files and try again.",
        "A seleção de arquivos ou o currículo salvo mudou. Revise os arquivos atuais e tente novamente.",
        "La selección de archivos o el currículum guardado cambió. Revisa los archivos actuales e inténtalo de nuevo.",
    ),
    "schedule_help": (
        "Scheduled runs use fixed UTC times and do not adjust for daylight saving time. More frequent runs can use "
        "your GitHub Actions minutes faster and can increase the chance of hitting job source rate limits.",
        "As execuções agendadas usam horários fixos em UTC e não seguem o horário de verão. Execuções mais frequentes "
        "podem consumir mais rapidamente os minutos do GitHub Actions e aumentar o risco de atingir os limites de "
        "requisições das fontes de vagas.",
        "Las ejecuciones programadas usan horarios fijos en UTC y no se ajustan al horario de verano. Las ejecuciones "
        "más frecuentes pueden agotar antes los minutos de GitHub Actions y aumentar el riesgo de alcanzar los límites "
        "de solicitudes de las fuentes de empleo.",
    ),
    "language": ("Language", "Idioma", "Idioma"),
    "theme": ("Theme", "Tema", "Tema"),
    "theme_auto": ("Auto", "Automático", "Automático"),
    "theme_light": ("Light", "Claro", "Claro"),
    "theme_dark": ("Dark", "Escuro", "Oscuro"),
    "missing_page": ("Page not found.", "Página não encontrada.", "Página no encontrada."),
    "method_not_allowed": ("Method not allowed.", "Método não permitido.", "Método no permitido."),
    "notification_result": (
        "Notification test: {result}", "Teste de notificação: {result}", "Prueba de notificación: {result}",
    ),
    "notification_success": ("Succeeded", "Concluído", "Correcta"),
    "notification_failure": ("Failed", "Falhou", "Fallida"),
    "draft_result": ("Résumé draft: {result}", "Rascunho do currículo: {result}", "Borrador del currículum: {result}"),
    "github_result": ("GitHub status: {result}", "Status do GitHub: {result}", "Estado de GitHub: {result}"),
    "profile_privacy": (
        "The wizard redacts common personal details locally. This is not anonymization. Publish only to a private "
        "repository and review the separate Gemini consent before enabling AI features.",
        "O assistente remove dados pessoais comuns localmente. Isso não é anonimização. Publique apenas em um "
        "repositório privado e revise o consentimento separado do Gemini antes de ativar recursos de IA.",
        "El asistente elimina datos personales comunes de forma local. Esto no es anonimización. Publica solo en "
        "un repositorio privado y revisa el consentimiento de Gemini antes de activar las funciones de IA.",
    ),
    "publication_help": (
        "Optional: verify the private destination to publish when you save. Grant Contents: Read and write only "
        "if publishing. With a token but without confirmation, the wizard only configures GitHub secrets.",
        "Opcional: verifique o destino privado para publicar ao salvar. Conceda Contents: Read and write apenas "
        "se for publicar. Com token, mas sem confirmação, o assistente só configura os segredos do GitHub.",
        "Opcional: verifica el destino privado para publicar al guardar. Otorga Contents: Read and write solo "
        "si vas a publicar. Con un token pero sin confirmación, el asistente solo configura secretos de GitHub.",
    ),
    "publication_repository_input": (
        "Private GitHub repository URL or owner/repo",
        "URL do repositório privado do GitHub ou proprietário/nome",
        "URL del repositorio privado de GitHub o propietario/nombre",
    ),
    "publication_repository_invalid": (
        "Enter a valid URL or owner/repo for your private copy, not the public template.",
        "Informe uma URL ou proprietário/nome válido da cópia privada, não do template público.",
        "Ingresa una URL o propietario/nombre válido de tu copia privada, no de la plantilla pública.",
    ),
    "publication_lookup": (
        "Verify private publication destination", "Verificar destino privado da publicação",
        "Verificar destino privado de publicación",
    ),
    "publication_checking": ("Verifying destination…", "Verificando destino…", "Verificando destino…"),
    "publication_token_required": (
        "Enter a fine-grained GitHub token to verify the destination.",
        "Informe um token granular do GitHub para verificar o destino.",
        "Ingresa un token de GitHub con permisos específicos para verificar el destino.",
    ),
    "publication_unverified": (
        "Could not confirm this private GitHub destination. Verify the destination again before publishing.",
        "Não foi possível confirmar esse destino privado no GitHub. Verifique o destino novamente antes de publicar.",
        "No se pudo confirmar este destino privado en GitHub. Verifica el destino otra vez antes de publicar.",
    ),
    "publication_destination": (
        "Private repository: {repo}. Default branch: {branch}.",
        "Repositório privado: {repo}. Branch padrão: {branch}.",
        "Repositorio privado: {repo}. Rama predeterminada: {branch}.",
    ),
    "publication_warning": (
        "Only user_profile.json (including saved preferences and company counts) and sanitized_resume.md are "
        "committed. Sanitized text can still contain personal information. Files remain in Git history after "
        "deletion. Raw uploads, optimizer drafts and credentials are not committed by the wizard.",
        "Só user_profile.json (com preferências salvas e contagens por empresa) e sanitized_resume.md entram no "
        "commit. O texto sanitizado ainda pode conter dados pessoais. Os arquivos permanecem no histórico do "
        "Git após a exclusão. O assistente não inclui uploads originais, rascunhos do otimizador ou credenciais.",
        "Solo se incluyen en el commit user_profile.json (con preferencias y conteos por empresa) y "
        "sanitized_resume.md. El texto sanitizado aún puede contener datos personales. Los archivos permanecen "
        "en el historial de Git tras borrarlos. No se incluyen archivos originales, borradores ni credenciales.",
    ),
    "publication_confirm": (
        "Publish my profile to this repository and branch when I save",
        "Publicar meu perfil neste repositório e nesta branch ao salvar",
        "Publicar mi perfil en este repositorio y esta rama al guardar",
    ),
    "publication_run_warning": (
        "Run workflows only after the profile is published successfully to this destination.",
        "Os fluxos só serão executados se o perfil for publicado com sucesso nesse destino.",
        "Los flujos solo se ejecutarán si el perfil se publica correctamente en este destino.",
    ),
    "publication_run_skipped": (
        "No workflows dispatched because profile publication was not confirmed.",
        "Nenhum fluxo foi disparado porque a publicação do perfil não foi confirmada.",
        "No se inició ningún flujo porque no se confirmó la publicación del perfil.",
    ),
    "document_title": ("AI Job Radar", "AI Job Radar", "AI Job Radar"),
    "progress": ("Setup progress", "Progresso da configuração", "Progreso de la configuración"),
    "prior_resume": (
        "Previous profile found (sanitized_resume.md). Upload a new PDF only to replace it.",
        "Perfil anterior encontrado (sanitized_resume.md). Envie outro PDF apenas para substituí-lo.",
        "Se encontró un perfil anterior (sanitized_resume.md). Sube otro PDF solo para reemplazarlo.",
    ),
    "connections_heading": (
        "Optional: Export LinkedIn connections (Connections.csv)",
        "Opcional: exporte suas conexões do LinkedIn (Connections.csv)",
        "Opcional: exporta tus contactos de LinkedIn (Connections.csv)",
    ),
    "connections_intro": (
        "Upload Connections.csv for referral alerts and company search. The entire web request, including all "
        "files, must fit within 16 MiB. Names and emails are discarded locally; only company counts are kept.",
        "Envie Connections.csv para alertas de indicação e busca de empresas. A solicitação web inteira, "
        "incluindo todos os arquivos, tem limite de 16 MiB. Só a contagem por empresa é mantida.",
        "Sube Connections.csv para alertas de referidos y búsqueda de empresas. La solicitud web completa, "
        "con todos los archivos, tiene un límite de 16 MiB. Solo se conserva el total por empresa.",
    ),
    "connections_step1": (
        "In LinkedIn, open Me → Settings & Privacy → Data privacy → Get a copy of your data.",
        "No LinkedIn, acesse Eu → Configurações e privacidade → Privacidade de dados → Obter uma cópia dos seus dados.",
        "En LinkedIn, abre Yo → Ajustes y privacidad → Privacidad de datos → Obtener una copia de tus datos.",
    ),
    "connections_step2": (
        "Select Connections and click Request archive.",
        "Selecione Conexões e clique em Solicitar arquivo.",
        "Selecciona Contactos y haz clic en Solicitar archivo.",
    ),
    "connections_step3": (
        "Upload Connections.csv below.",
        "Envie Connections.csv abaixo.",
        "Sube Connections.csv aquí.",
    ),
    "connections_label": (
        "LinkedIn Connections CSV (optional, up to 10 MiB)",
        "CSV de conexões do LinkedIn (opcional, até 10 MiB)",
        "CSV de contactos de LinkedIn (opcional, hasta 10 MiB)",
    ),
    "opt_heading": (
        "Generate a résumé draft without running a job search or audit",
        "Gere um rascunho de currículo sem executar uma busca ou auditoria",
        "Genera un borrador de currículum sin ejecutar una búsqueda ni una auditoría",
    ),
    "opt_intro": (
        "Preview a draft without saving it or running a workflow. Only applying it replaces your active profile.",
        "Veja o rascunho sem salvar nem executar um fluxo de trabalho. Seu perfil só muda se você aplicar o rascunho.",
        "Revisa el borrador sin guardarlo ni ejecutar un flujo de trabajo. Tu perfil solo cambia si lo aplicas.",
    ),
    "preview_consent": (
        "Send sanitized résumé and Growth text to Google Gemini for this preview only",
        "Enviar currículo e realizações sanitizados ao Google Gemini apenas para esta prévia",
        "Enviar el currículum y los logros sin datos personales a Google Gemini solo para esta vista previa",
    ),
    "quick_key": ("Gemini API key", "Chave da API do Gemini", "Clave de la API de Gemini"),
    "quick_key_hint": (
        "Create a free Gemini API key in Google AI Studio.",
        "Crie uma chave gratuita da API do Gemini no Google AI Studio.",
        "Crea una clave gratuita de la API de Gemini en Google AI Studio.",
    ),
    "key_placeholder": ("Paste your API key", "Cole sua chave da API", "Pega tu clave de la API"),
    "gemini_key_carried": (
        "The Gemini key from Step 1 is filled in for this tab only. You can change or clear it. "
        "The wizard only saves it to GitHub Secrets if you enable Gemini and provide a GitHub token when saving.",
        "A chave do Gemini da etapa 1 já está preenchida nesta aba. Você pode alterá-la ou apagá-la. "
        "O wizard só a salva nos segredos do GitHub se você ativar o Gemini e informar um token do GitHub ao salvar.",
        "La clave de Gemini del paso 1 ya está ingresada en esta pestaña. Puedes cambiarla o borrarla. "
        "El asistente solo la guarda en los secretos de GitHub si activas Gemini "
        "e ingresas un token de GitHub al guardar.",
    ),
    "generate": ("Generate résumé draft", "Gerar rascunho de currículo", "Generar borrador de currículum"),
    "preview_label": (
        "Résumé draft preview",
        "Prévia do rascunho de currículo",
        "Vista previa del borrador de currículum",
    ),
    "apply": (
        "Use this draft as my active profile",
        "Usar este rascunho no meu perfil",
        "Usar este borrador en mi perfil",
    ),
    "copy": ("Copy Markdown", "Copiar Markdown", "Copiar Markdown"),
    "role_search": ("Find more roles", "Buscar mais cargos", "Buscar más puestos"),
    "role_search_help": (
        "Check four public feeds for up to 20 roles. The wizard uses your résumé locally. "
        "No GitHub token is required. This preview does not publish or send your résumé to Gemini.",
        "Consulte quatro feeds públicos para encontrar até 20 cargos. O wizard usa seu currículo localmente. "
        "Não é preciso um token do GitHub. A prévia não publica nem envia seu currículo ao Gemini.",
        "Consulta cuatro feeds públicos para encontrar hasta 20 puestos. El asistente usa tu currículum localmente. "
        "No necesitas un token de GitHub. La vista previa no publica ni envía tu currículum a Gemini.",
    ),
    "role_search_busy": (
        "Checking public feeds…", "Consultando feeds públicos…", "Consultando feeds públicos…",
    ),
    "role_search_ready": (
        "Select roles to add.",
        "Selecione os cargos que deseja adicionar.",
        "Selecciona los puestos que quieras añadir.",
    ),
    "role_search_empty": (
        "No new roles in this preview.",
        "Nenhum cargo novo nesta prévia.",
        "No hay puestos nuevos en esta vista previa.",
    ),
    "role_search_error": (
        "Could not complete the preview.",
        "Não foi possível concluir a prévia.",
        "No se pudo completar la vista previa.",
    ),
    "role_search_select_all": ("Select all", "Selecionar todos", "Seleccionar todos"),
    "role_search_all_selected": (
        "All suggested roles selected.",
        "Todos os cargos sugeridos foram selecionados.",
        "Se seleccionaron todos los puestos sugeridos.",
    ),
    "role_search_add": ("Add selected roles", "Adicionar selecionados", "Añadir selección"),
    "role_search_results": ("Suggested roles", "Cargos sugeridos", "Puestos sugeridos"),
    "role_search_added": (
        "Roles added to your target list.",
        "Cargos adicionados à lista de cargos-alvo.",
        "Puestos añadidos a la lista de puestos objetivo.",
    ),
    "role_search_select_required": (
        "Select at least one role to add.",
        "Selecione pelo menos um cargo para adicionar.",
        "Selecciona al menos un puesto para añadir.",
    ),
    "role_search_already_added": (
        "The selected roles are already in your target list.",
        "Os cargos selecionados já estão na lista de cargos-alvo.",
        "Los puestos seleccionados ya están en la lista de puestos objetivo.",
    ),
    "role_search_partial": (
        "Some sources were limited or unavailable. These results are not exhaustive.",
        "Algumas fontes foram limitadas ou indisponíveis. Esta prévia não cobre todas as vagas.",
        "Algunas fuentes tuvieron límites o no estaban disponibles. Los resultados no son exhaustivos.",
    ),
    "role_search_gaps": ("Experience gaps:", "Lacunas de experiência:", "Brechas de experiencia:"),
    "roles_placeholder": (
        "e.g., Senior Support Engineer, Software Engineer",
        "Ex.: engenheiro sênior de suporte, engenheiro de software",
        "P. ej., ingeniero sénior de soporte, ingeniero de software",
    ),
    "salary_usd": (
        "Desired monthly salary (USD; informational)",
        "Salário mensal desejado (USD; informativo)",
        "Sueldo mensual deseado (USD; informativo)",
    ),
    "salary_brl": (
        "Desired monthly salary (BRL; informational)",
        "Salário mensal desejado (BRL; informativo)",
        "Sueldo mensual deseado (BRL; informativo)",
    ),
    "min_fit": (
        "Minimum radar match score (%, default 40)",
        "Pontuação mínima de compatibilidade do radar (%, padrão 40)",
        "Puntuación mínima de compatibilidad del radar (%, valor predeterminado 40)",
    ),
    "max_age": ("Max. job age (days)", "Idade máxima das vagas (dias)", "Antigüedad máxima de las vacantes (días)"),
    "linkedin_alert_link": (
        "Open job search on LinkedIn", "Abrir busca de vagas no LinkedIn", "Abrir búsqueda de vacantes en LinkedIn",
    ),
    "linkedin_alert_roles_label": (
        "Job titles used in the LinkedIn search:",
        "Cargos usados na busca do LinkedIn:",
        "Puestos usados en la búsqueda de LinkedIn:",
    ),
    "linkedin_alert_hint": (
        "This button opens a LinkedIn search with up to five roles and your region. It does not create an alert. "
        "On LinkedIn, check the filters, turn on Set alert, and enable email notifications. "
        "The radar does not request Gmail access or read your inbox. To test importing alerts, "
        "download an alert email as an .eml file and use the offline reader.",
        "Este botão abre uma busca no LinkedIn com até cinco cargos e sua região, mas não cria o alerta. "
        "No LinkedIn, confira os filtros, ative Criar alerta e habilite as notificações por e-mail. "
        "O radar não pede acesso ao Gmail nem lê sua caixa de entrada. Para testar a importação, "
        "baixe um e-mail de alerta como arquivo .eml e use o leitor offline.",
        "Este botón abre una búsqueda en LinkedIn con hasta cinco puestos y tu región, pero no crea la alerta. "
        "En LinkedIn, revisa los filtros, activa Crear alerta y habilita las notificaciones por correo. "
        "El radar no solicita acceso a Gmail ni lee tu bandeja de entrada. Para probar la importación, "
        "descarga un correo de alerta como archivo .eml y usa el lector sin conexión.",
    ),
    "senior_only": (
        "Exclude junior, intern and entry-level roles",
        "Excluir vagas de nível júnior e estágio",
        "Excluir vacantes júnior, de practicantes y de nivel inicial",
    ),
    "telegram_help": (
        "Telegram token: Send /newbot to @BotFather and copy the token.",
        "Token do Telegram: envie /newbot para @BotFather e copie o token.",
        "Token de Telegram: envía /newbot a @BotFather y copia el token.",
    ),
    "chat_help": (
        "Telegram chat ID: Send /start to your own bot. Use getUpdates on the official Telegram Bot API "
        "(api.telegram.org) to read message.chat.id. Never share your bot token with third parties.",
        "ID do chat: envie /start para seu próprio bot. Use getUpdates na API oficial de bots do Telegram "
        "(api.telegram.org) para ler message.chat.id. Nunca compartilhe o token com terceiros.",
        "ID de chat: envía /start a tu propio bot. Usa getUpdates en la API oficial de bots de Telegram "
        "(api.telegram.org) para leer message.chat.id. Nunca compartas el token con terceros.",
    ),
    "gmail_help": (
        "Gmail: Enable 2-Step Verification in your Google Account, then create a 16-character app password.",
        "Gmail: ative a verificação em duas etapas na Conta do Google e crie uma senha de app de 16 caracteres.",
        "Gmail: activa la verificación en dos pasos de tu Cuenta de Google y crea una contraseña de 16 caracteres.",
    ),
    "gemini_help": (
        "Gemini (optional): Create an API key in Google AI Studio.",
        "Gemini (opcional): crie uma chave da API no Google AI Studio.",
        "Gemini (opcional): crea una clave de la API en Google AI Studio.",
    ),
    "gmail_address": ("Gmail address", "Endereço do Gmail", "Dirección de Gmail"),
    "gmail_password": (
        "Gmail app password (16 characters)",
        "Senha de app do Gmail (16 caracteres)",
        "Contraseña de aplicación de Gmail (16 caracteres)",
    ),
    "telegram_token": (
        "Telegram token (@BotFather)",
        "Token do Telegram (@BotFather)",
        "Token de Telegram (@BotFather)",
    ),
    "telegram_chat": (
        "Telegram chat ID (getUpdates)",
        "ID do chat do Telegram (getUpdates)",
        "ID de chat de Telegram (getUpdates)",
    ),
    "optimize_on_save": (
        "Generate a résumé draft with Gemini (optimized_resume_suggestion.md)",
        "Gerar um rascunho de currículo com o Gemini (optimized_resume_suggestion.md)",
        "Generar un borrador de currículum con Gemini (optimized_resume_suggestion.md)",
    ),
    "license": ("CC BY 4.0", "CC BY 4.0", "CC BY 4.0"),
    "required": ("Complete this field.", "Preencha este campo.", "Completa este campo."),
    "resume_required": (
        "Select your résumé PDF.",
        "Selecione seu currículo em PDF.",
        "Selecciona tu currículum en PDF.",
    ),
    "email_invalid": ("Enter a valid email address.", "Informe um e-mail válido.", "Ingresa un correo válido."),
    "number_invalid": ("Enter a whole number.", "Informe um número inteiro.", "Ingresa un número entero."),
    "number_min": ("Enter {min} or more.", "Informe {min} ou mais.", "Ingresa {min} o más."),
    "number_max": ("Enter {max} or less.", "Informe {max} ou menos.", "Ingresa {max} o menos."),
    "field_invalid": (
        "Check the value of this field.",
        "Verifique o valor deste campo.",
        "Revisa el valor de este campo.",
    ),
    "label_error": ("{field}: {error}", "{field}: {error}", "{field}: {error}"),
    "allow_preview": (
        "Allow Gemini for this preview first.",
        "Autorize o Gemini para esta prévia.",
        "Autoriza Gemini para esta vista previa.",
    ),
    "key_required": (
        "Enter your Gemini API key.",
        "Informe sua chave da API do Gemini.",
        "Ingresa tu clave de Gemini.",
    ),
    "generating": (
        "Generating résumé draft…",
        "Gerando rascunho de currículo…",
        "Generando borrador de currículum…",
    ),
    "applying": ("Applying the draft…", "Aplicando o rascunho…", "Aplicando el borrador…"),
    "analyzing": (
        "Reading and sanitizing your documents…",
        "Lendo e sanitizando seus documentos…",
        "Leyendo y eliminando datos personales de tus documentos…",
    ),
    "processed": (
        "Documents processed and sanitized.",
        "Documentos processados e sanitizados.",
        "Documentos procesados y sin datos personales.",
    ),
    "upload_failed": (
        "Could not process your documents. Check the files and try again.",
        "Não foi possível processar seus documentos. Verifique os arquivos e tente novamente.",
        "No se pudieron procesar tus documentos. Revisa los archivos e inténtalo de nuevo.",
    ),
    "request_failed": (
        "Request failed. Try again.",
        "A solicitação falhou. Tente novamente.",
        "La solicitud falló. Inténtalo de nuevo.",
    ),
    "gemini_retrying": (
        "The Gemini model is temporarily unavailable (HTTP 503). Retrying once…",
        "O modelo do Gemini está temporariamente indisponível (HTTP 503). Tentando mais uma vez…",
        "El modelo de Gemini no está disponible temporalmente (HTTP 503). Reintentando una vez…",
    ),
    "gemini_model_not_found": (
        "The Gemini model was not found (HTTP 404). Trying another available model…",
        "O modelo do Gemini não foi encontrado (HTTP 404). Tentando outro modelo disponível…",
        "No se encontró el modelo de Gemini (HTTP 404). Probando otro modelo disponible…",
    ),
    "gemini_fallback": (
        "The Gemini model is still unavailable (HTTP 503). Trying another available model…",
        "O modelo do Gemini continua indisponível (HTTP 503). Tentando outro modelo disponível…",
        "El modelo de Gemini sigue sin estar disponible (HTTP 503). Probando otro modelo disponible…",
    ),
    "draft_ready": ("Draft ready for review.", "Rascunho pronto para revisão.", "Borrador listo para revisar."),
    "applied": (
        "Draft applied to your active profile.",
        "Rascunho aplicado ao seu perfil.",
        "El borrador se aplicó a tu perfil.",
    ),
    "copied": ("Markdown copied.", "Markdown copiado.", "Se copió el Markdown."),
    "copy_failed": (
        "Could not copy. Select and copy the draft manually.",
        "Não foi possível copiar. Selecione e copie o rascunho manualmente.",
        "No se pudo copiar. Selecciona y copia el borrador manualmente.",
    ),
    "saved": ("Local configuration saved", "Configuração local salva", "Configuración local guardada"),
}

# Web-only spelling and wording fixes; do not change unrelated consumers of STRINGS.
_OVERRIDES = {
    "pt-BR": {
        "title": "AI Job Radar: configuração guiada",
        "warn": "Use um repositório PRIVADO. E-mails, telefones, documentos, endereços e links pessoais são removidos.",
        "pct_tpl": "{p}% concluído",
        "cv": "Currículo em PDF (obrigatório)",
        "cv_opt": "Currículo em PDF (opcional, já carregado)",
        "gr": "Documento de Growth ou realizações (opcional)",
        "s2": "2. Trilha de carreira, cargos, região e frequência",
        "p_auto": "Detectada pelo currículo (recomendado)",
        "p_sup": "Suporte técnico / SRE / Escalonamento",
        "p_sec": "Cibersegurança / Segurança na nuvem / SecOps",
        "roles": "Cargos-alvo (separados por vírgula)",
        "geo": "Região remota desejada",
        "win_s": "Horário mais cedo para iniciar o turno",
        "win_e": "Horário mais tarde para terminar o turno",
        "h_win": "Limites de disponibilidade, não duração do turno. Ex.: começar a partir das 06:00 e sair até 22:00.",
        "s3": "3. Canal de notificação e auditoria com IA",
        "chan": "Canal de notificação",
        "c_tg": "Telegram (recomendado, @BotFather e getUpdates)",
        "c_em": "E-mail (Gmail com senha de app)",
        "next2": "Próximo: cargos e frequência →",
        "next3": "Próximo: notificações →",
        "help": "Ajuda: como obter token do Telegram, ID do chat, senha do Gmail ou chave do Gemini",
        "credits": "Criado por Alexandre Pezzini • Compartilhe e adapte com atribuição",
    },
    "es-MX": {
        "title": "AI Job Radar: configuración guiada",
        "warn": (
            "Usa un repositorio PRIVADO. Se eliminan correos, teléfonos, identificaciones, "
            "domicilios y enlaces personales."
        ),
        "cv": "Currículum en PDF (obligatorio)",
        "cv_opt": "Currículum en PDF (opcional, ya cargado)",
        "gr": "Archivo de Growth o logros (opcional)",
        "s2": "2. Área profesional, puestos, región y frecuencia",
        "preset": "Área profesional (filtros predefinidos)",
        "p_auto": "Detectada a partir del currículum (recomendado)",
        "p_sup": "Soporte técnico / SRE / Escalamiento",
        "p_swe": "Ingeniería de software / DevOps",
        "p_sec": "Ciberseguridad / Seguridad en la nube / SecOps",
        "geo": "Región remota preferida",
        "freq": "Frecuencia de búsqueda",
        "win_s": "Hora más temprana para iniciar el turno",
        "win_e": "Hora más tardía para terminar el turno",
        "h_win": "Límites de disponibilidad, no duración del turno. Por ejemplo, de las 06:00 a las 22:00.",
        "s3": "3. Canal de notificación y auditoría con IA",
        "chan": "Canal de notificación",
        "c_tg": "Telegram (recomendado, @BotFather y getUpdates)",
        "c_em": "Correo (Gmail con contraseña de aplicación)",
        "help": "Ayuda: cómo obtener un token de Telegram, ID de chat, contraseña de Gmail o clave de Gemini",
        "credits": "Desarrollado por Alexandre Pezzini • Comparte y adapta con atribución",
    },
}

WIZARD_UI_STRINGS = {
    locale: {
        **{key: STRINGS[locale][key] for key in _SHARED_KEYS},
        **{key: values[index] for key, values in _COPY.items()},
        **_OVERRIDES.get(locale, {}),
        **GEMINI_SETUP_STRINGS[locale],
        **{key: PROVISIONING_STRINGS[locale][key] for key in ("pat_label", "pat_hint", "pat_run_web")},
        "setup_save_failed": WIZARD_SECURITY_STRINGS[locale]["setup_save_failed"],
    }
    for index, locale in enumerate(LOCALE_OPTIONS)
}

_ATS_KEYS = (
    "ats_title", "ats_resume", "ats_job", "ats_analyze", "ats_gaps", "ats_prompt",
    "ats_review", "ats_tailor", "ats_download", "ats_none", "ats_counts", "ats_hazard", "ats_matched",
)
_ATS_COPY = {
    "en-US": (
        "ATS Résumé Optimizer", "Résumé text", "Target job description", "Analyze résumé",
        "Missing keywords / gaps", "Review the exact Gemini prompt",
        "I reviewed the prompt and consent to sending it to Gemini.", "Tailor with Gemini",
        "Download Markdown", "None found", "Headings / employment date ranges / measurable bullets",
        "Check tables, columns, or extraction errors.", "Matched keywords",
    ),
    "pt-BR": (
        "Otimizador de Currículo ATS", "Texto do currículo", "Descrição da vaga", "Analisar currículo",
        "Palavras-chave ausentes / lacunas", "Revise o prompt exato do Gemini",
        "Revisei o prompt e autorizo o envio ao Gemini.", "Adaptar com Gemini",
        "Baixar Markdown", "Nenhuma", "Seções / períodos de trabalho / itens com métricas",
        "Verifique tabelas, colunas ou erros de extração.", "Palavras-chave encontradas",
    ),
    "es-MX": (
        "Optimizador de Currículum ATS", "Texto del currículum", "Descripción de la vacante",
        "Analizar currículum", "Palabras clave faltantes / brechas", "Revisa el mensaje exacto para Gemini",
        "Revisé el mensaje y autorizo su envío a Gemini.", "Adaptar con Gemini",
        "Descargar Markdown", "Ninguna", "Secciones / periodos de trabajo / viñetas con métricas",
        "Revisa tablas, columnas o errores de extracción.", "Palabras clave encontradas",
    ),
}
for _locale, _copy in _ATS_COPY.items():
    WIZARD_UI_STRINGS[_locale].update(zip(_ATS_KEYS, _copy, strict=True))

for _key, _values in {
    "ats_contact_title": ("Contact details for local export", "Dados de contato para exportação local",
                          "Datos de contacto para exportación local"),
    "ats_contact_help": ("Contact details stay in the local session and are removed from Gemini prompts.",
                         "Os dados de contato ficam na sessão local e são removidos dos prompts do Gemini.",
                         "Los datos de contacto quedan en la sesión local y se eliminan de los mensajes de Gemini."),
    "ats_progress": ("Tailoring résumé with Gemini…", "Adaptando o currículo com o Gemini…",
                     "Adaptando el currículum con Gemini…"),
    "ats_success": ("Tailoring complete. Export preview updated.",
                    "Adaptação concluída. Prévia da exportação atualizada.",
                    "Adaptación completa. Vista previa de exportación actualizada."),
    "ats_success_verify": (
        "Tailoring complete. Export preview updated. "
        "Verify numbers not found in your source résumé: {numbers}",
        "Adaptação concluída. Prévia da exportação atualizada. "
        "Confira os números que não constavam no currículo original: {numbers}",
        "Adaptación completa. Vista previa de exportación actualizada. "
        "Verifica los números que no estaban en tu currículum original: {numbers}",
    ),
    "ats_blocked": ("Contact details could not be safely removed. Gemini is blocked.",
                    "Não foi possível remover os dados com segurança. O Gemini está bloqueado.",
                    "No se pudieron eliminar los datos de forma segura. Gemini está bloqueado."),
    "ats_print": ("Print / Save as PDF", "Imprimir / Salvar como PDF", "Imprimir / Guardar como PDF"),
    "ats_a4_preview": (
        "Show A4 page breaks (estimated)",
        "Mostrar quebras de página A4 (estimadas)",
        "Mostrar saltos de página A4 (estimados)",
    ),
    "ats_a4_help": (
        "Estimated A4 layout (210 × 297 mm, 12 mm / 16 mm margins). "
        "Final PDF breaks depend on your browser’s print settings.",
        "Layout A4 estimado (210 × 297 mm, margens de 12 mm / 16 mm). "
        "As quebras finais do PDF dependem das configurações de impressão do navegador.",
        "Diseño A4 estimado (210 × 297 mm, márgenes de 12 mm / 16 mm). "
        "Los saltos finales del PDF dependen de la configuración de impresión del navegador.",
    ),
    "ats_a4_pages_one": (
        "Estimated A4 length: 1 page",
        "Extensão A4 estimada: 1 página",
        "Extensión A4 estimada: 1 página",
    ),
    "ats_a4_pages_many": (
        "Estimated A4 length: {count} pages",
        "Extensão A4 estimada: {count} páginas",
        "Extensión A4 estimada: {count} páginas",
    ),
    "ats_a4_page_label": (
        "Page {page} · A4 (estimated)",
        "Página {page} · A4 (estimada)",
        "Página {page} · A4 (estimada)",
    ),
    "session_key_gemini": (
        "Gemini API key is saved for this tab until you clear it or close the tab.",
        "A chave de API do Gemini está salva nesta aba até você limpá-la ou fechar a aba.",
        "La clave de API de Gemini está guardada en esta pestaña hasta que la borres o cierres la pestaña.",
    ),
    "session_key_github": (
        "GitHub token is saved for this tab until you clear it or close the tab.",
        "O token do GitHub está salvo nesta aba até você limpá-lo ou fechar a aba.",
        "El token de GitHub está guardado en esta pestaña hasta que lo borres o cierres la pestaña.",
    ),
    "session_key_notify": (
        "Notification credentials are saved for this tab until you clear them or close the tab.",
        "As credenciais de notificação estão salvas nesta aba até você limpá-las ou fechar a aba.",
        "Las credenciales de notificación están guardadas en esta pestaña hasta que las borres o cierres la pestaña.",
    ),
    "clear_gemini_key": ("Clear Gemini key", "Limpar chave do Gemini", "Borrar clave de Gemini"),
    "clear_github_token": ("Clear GitHub token", "Limpar token do GitHub", "Borrar token de GitHub"),
    "clear_notify_keys": (
        "Clear notification credentials", "Limpar credenciais de notificação", "Borrar credenciales de notificación",
    ),
    "session_keys_cleared": (
        "Saved session key cleared.", "Chave salva na sessão removida.", "Se borró la clave guardada en la sesión.",
    ),
}.items():
    for _locale, _value in zip(LOCALE_OPTIONS, _values, strict=True):
        WIZARD_UI_STRINGS[_locale][_key] = _value
