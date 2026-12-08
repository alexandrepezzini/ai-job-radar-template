"""Frontend-only copy for the local web setup wizard."""

from i18n import STRINGS, WIZARD_SECURITY_STRINGS
from provisioning_strings import PROVISIONING_STRINGS
from setup_wizard import GEMINI_SETUP_STRINGS

LOCALE_OPTIONS = {"en-US": "English (US)", "pt-BR": "Português (BR)", "es-MX": "Español (MX)"}
HTML_LANG = {"en-US": "en", "pt-BR": "pt-BR", "es-MX": "es-MX"}
_SHARED_KEYS = """
title warn step_tpl pct_tpl s1 cv cv_opt h_cv gr h_gr s2 preset p_auto p_sup p_swe p_sec p_gen
roles geo h_geo freq utc win_s win_e h_win s3 chan c_tg c_em next2 next3 prev save saving help credits
""".split()

# Keep each row together so that additions cannot omit one of the supported locales.
_COPY = {
    "language": ("Language", "Idioma", "Idioma"),
    "missing_page": ("Page not found.", "Página não encontrada.", "Página no encontrada."),
    "method_not_allowed": ("Method not allowed.", "Método não permitido.", "Método no permitido."),
    "notification_result": (
        "Notification test: {result}", "Teste de notificação: {result}", "Prueba de notificación: {result}",
    ),
    "notification_success": ("Succeeded", "Concluído", "Correcta"),
    "notification_failure": ("Failed", "Falhou", "Fallida"),
    "draft_result": ("Résumé draft: {result}", "Rascunho do currículo: {result}", "Borrador del currículum: {result}"),
    "github_result": ("GitHub status: {result}", "Status do GitHub: {result}", "Estado de GitHub: {result}"),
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
        "Upload Connections.csv for referral alerts and company search. Names and email addresses are discarded "
        "locally; only company counts are kept.",
        "Envie Connections.csv para receber alertas de indicação e buscar empresas. Nomes e e-mails são "
        "descartados localmente; só é guardada a contagem por empresa.",
        "Sube Connections.csv para recibir alertas de referidos y buscar empresas. Los nombres y correos se "
        "descartan localmente; solo se guarda el total por empresa.",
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
        "LinkedIn Connections CSV (optional)",
        "CSV de conexões do LinkedIn (opcional)",
        "CSV de contactos de LinkedIn (opcional)",
    ),
    "opt_heading": (
        "Generate an ATS résumé draft without running a job search or audit",
        "Gere um rascunho de currículo para ATS sem executar busca ou auditoria",
        "Genera un borrador de currículum para ATS sin ejecutar una búsqueda ni una auditoría",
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
    "generate": ("Generate ATS résumé draft", "Gerar rascunho de currículo para ATS", "Generar borrador para ATS"),
    "preview_label": (
        "ATS résumé draft preview",
        "Prévia do currículo para ATS",
        "Vista previa del currículum para ATS",
    ),
    "apply": (
        "Use this draft as my active profile",
        "Usar este rascunho no meu perfil",
        "Usar este borrador en mi perfil",
    ),
    "copy": ("Copy Markdown", "Copiar Markdown", "Copiar Markdown"),
    "roles_placeholder": (
        "e.g., Senior Support Engineer, Software Engineer",
        "Ex.: engenheiro sênior de suporte, engenheiro de software",
        "P. ej., ingeniero sénior de soporte, ingeniero de software",
    ),
    "salary_usd": (
        "Min. monthly salary (USD, 0 = any)",
        "Salário mensal mínimo (USD, 0 = sem mínimo)",
        "Sueldo mensual mínimo (USD, 0 = sin mínimo)",
    ),
    "salary_brl": (
        "Min. monthly salary (BRL, 0 = any)",
        "Salário mensal mínimo (BRL, 0 = sem mínimo)",
        "Sueldo mensual mínimo (BRL, 0 = sin mínimo)",
    ),
    "min_fit": (
        "Min. ATS match % (default 40)",
        "Compatibilidade ATS mínima (%, padrão 40)",
        "Compatibilidad mínima para ATS (%, valor predeterminado 40)",
    ),
    "max_age": ("Max. job age (days)", "Idade máxima das vagas (dias)", "Antigüedad máxima de las vacantes (días)"),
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
        "Telegram chat ID: Send /start to @userinfobot, copy your numeric ID, and start your new bot.",
        "ID do chat: envie /start para @userinfobot, copie seu ID numérico e inicie seu novo bot.",
        "ID de chat: envía /start a @userinfobot, copia tu ID numérico e inicia tu nuevo bot.",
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
        "Telegram chat ID (@userinfobot)",
        "ID do chat do Telegram (@userinfobot)",
        "ID de chat de Telegram (@userinfobot)",
    ),
    "optimize_on_save": (
        "Generate an ATS résumé draft with Gemini (optimized_resume_suggestion.md)",
        "Gerar um rascunho de currículo para ATS com o Gemini (optimized_resume_suggestion.md)",
        "Generar un borrador de currículum para ATS con Gemini (optimized_resume_suggestion.md)",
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
        "Generating ATS résumé draft…",
        "Gerando rascunho de currículo para ATS…",
        "Generando borrador de currículum para ATS…",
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
        "h_gr": "Aceita .pdf, .md ou .txt com métricas recentes.",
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
        "c_tg": "Telegram (recomendado, @BotFather + @userinfobot)",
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
        "h_gr": "Acepta .pdf, .md o .txt con métricas recientes.",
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
        "c_tg": "Telegram (recomendado, @BotFather + @userinfobot)",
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
