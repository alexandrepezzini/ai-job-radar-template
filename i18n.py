from typing import Any

CAREER_PRESET_LABELS = {
    "auto_resume": "p_auto",
    "support_sre": "p_sup",
    "software_eng": "p_swe",
    "cybersecurity": "p_sec",
    "general_remote": "p_gen",
}

RESUME_OPTIMIZER_STRINGS = {
    "en-US": {
        "disabled": "Gemini is disabled. Opt in through the setup wizard before sending your profile to Google.",
        "missing_key": "A Gemini API key is required.",
        "missing_resume": "Could not read the saved résumé (sanitized_resume.md).",
        "empty_resume": "No usable résumé or Growth text was found.",
        "listing_failed": "Could not list Gemini models. No draft was generated.",
        "request_failed": "The Gemini request failed. No draft was generated.",
        "request_status": "The Gemini request failed (HTTP {status}). No draft was generated.",
        "models_unavailable": "The Gemini models tried were unavailable (HTTP 404). No draft was generated.",
        "timeout": "The Gemini request timed out. No draft was generated.",
        "rate_limited": (
            "Gemini returned a quota or rate limit error. Check your project’s quota or try again later. "
            "No draft was generated."
        ),
        "upstream_unavailable": "Gemini is temporarily unavailable. Try again later. No draft was generated.",
        "bad_request": (
            "Gemini rejected the request payload or input size. Try a shorter résumé or check your API key. "
            "No draft was generated."
        ),
        "failed_precondition": (
            "Gemini rejected the request because a project or region prerequisite was not met (such as billing "
            "or free-tier eligibility). No draft was generated."
        ),
        "conflict": "Gemini aborted the request due to a conflict. Try again. No draft was generated.",
        "unsupported": (
            "This Gemini model or feature is not supported on the configured endpoint. No draft was generated."
        ),
        "payment_required": (
            "Gemini returned HTTP 402 (Payment Required). Prepay credits or active billing are required for this "
            "API key or project. No draft was generated."
        ),
        "invalid_key": (
            "Gemini denied access. Check that your key is valid and permitted to use the Gemini API. "
            "No draft was generated."
        ),
        "output_limit": "Gemini hit its output limit before finishing. Try a shorter résumé. No draft was generated.",
        "safety": "Gemini blocked the request or draft under its safety policy. No draft was generated.",
        "invalid_response": "Gemini did not return a valid three-section draft.",
        "write_failed": "Could not save your résumé draft.",
        "generated": "Résumé draft generated with {model}. Review it before adopting it.",
        "title": "Résumé and Career Strategy Draft",
        "model": "Gemini model: `{model}`",
        "numbers": "⚠ Numbers to verify: {numbers}",
        "section_resume": "Résumé Draft",
        "section_keywords": "Keyword and Skill Matrix",
        "section_tips": "Search and Positioning Recommendations",
        "no_preview": "No résumé draft preview to apply.",
        "invalid_preview": "The preview does not contain a valid résumé section. Generate a new draft.",
        "adoption_failed": "Could not save the résumé draft as your active profile.",
        "adopted": "Only the résumé section was saved as your active profile.",
    },
    "pt-BR": {
        "disabled": "O Gemini está desativado. Autorize o uso na configuração antes de enviar seu perfil ao Google.",
        "missing_key": "É necessário informar uma chave de API do Gemini.",
        "missing_resume": "Não foi possível ler o currículo salvo (sanitized_resume.md).",
        "empty_resume": "Nenhum texto de currículo ou realizações pôde ser aproveitado.",
        "listing_failed": "Não foi possível listar os modelos do Gemini. Nenhum rascunho foi gerado.",
        "request_failed": "A solicitação ao Gemini falhou. Nenhum rascunho foi gerado.",
        "request_status": "A solicitação ao Gemini falhou (HTTP {status}). Nenhum rascunho foi gerado.",
        "models_unavailable": (
            "Os modelos do Gemini consultados estavam indisponíveis (HTTP 404). Nenhum rascunho foi gerado."
        ),
        "timeout": "O tempo da solicitação ao Gemini se esgotou. Nenhum rascunho foi gerado.",
        "rate_limited": (
            "O Gemini retornou um erro de cota ou limite de solicitações. Confira a cota do projeto ou tente "
            "novamente mais tarde. Nenhum rascunho foi gerado."
        ),
        "upstream_unavailable": (
            "O Gemini está temporariamente indisponível. Tente novamente mais tarde. Nenhum rascunho foi gerado."
        ),
        "bad_request": (
            "O Gemini rejeitou a solicitação ou o tamanho do conteúdo enviado. Tente um currículo mais curto "
            "ou verifique sua chave de API. Nenhum rascunho foi gerado."
        ),
        "failed_precondition": (
            "O Gemini rejeitou a solicitação porque um pré-requisito do projeto ou da região não foi atendido "
            "(como faturamento ou elegibilidade do nível gratuito). Nenhum rascunho foi gerado."
        ),
        "conflict": "O Gemini interrompeu a solicitação por um conflito. Tente novamente. Nenhum rascunho foi gerado.",
        "unsupported": (
            "Este modelo ou recurso do Gemini não é compatível com o endpoint configurado. Nenhum rascunho foi gerado."
        ),
        "payment_required": (
            "O Gemini retornou HTTP 402 (Pagamento Necessário). Este projeto ou chave de API exige créditos "
            "pré-pagos ou faturamento ativo. Nenhum rascunho foi gerado."
        ),
        "invalid_key": (
            "O Gemini negou o acesso. Verifique se a chave é válida e tem permissão para usar a API do Gemini. "
            "Nenhum rascunho foi gerado."
        ),
        "output_limit": (
            "O Gemini atingiu o limite de saída antes de terminar. Tente um currículo mais curto. "
            "Nenhum rascunho foi gerado."
        ),
        "safety": (
            "O Gemini bloqueou a solicitação ou o rascunho por sua política de segurança. Nenhum rascunho foi gerado."
        ),
        "invalid_response": "O Gemini não retornou um rascunho válido com três seções.",
        "write_failed": "Não foi possível salvar o rascunho do currículo.",
        "generated": "Rascunho de currículo gerado com {model}. Revise-o antes de adotá-lo.",
        "title": "Rascunho de currículo e estratégia de carreira",
        "model": "Modelo do Gemini: `{model}`",
        "numbers": "⚠ Números a verificar: {numbers}",
        "section_resume": "Rascunho de currículo",
        "section_keywords": "Matriz de palavras-chave e competências",
        "section_tips": "Recomendações de busca e posicionamento",
        "no_preview": "Não há uma prévia do rascunho de currículo para aplicar.",
        "invalid_preview": "A prévia não contém uma seção de currículo válida. Gere um novo rascunho.",
        "adoption_failed": "Não foi possível salvar o rascunho de currículo como seu perfil ativo.",
        "adopted": "Apenas a seção do currículo foi salva como seu perfil ativo.",
    },
    "es-MX": {
        "disabled": "Gemini está desactivado. Autoriza su uso en la configuración antes de enviar tu perfil a Google.",
        "missing_key": "Se requiere una clave de API de Gemini.",
        "missing_resume": "No se pudo leer el currículum guardado (sanitized_resume.md).",
        "empty_resume": "No se encontró texto utilizable del currículum o de los logros.",
        "listing_failed": "No se pudieron listar los modelos de Gemini. No se generó ningún borrador.",
        "request_failed": "La solicitud a Gemini falló. No se generó ningún borrador.",
        "request_status": "La solicitud a Gemini falló (HTTP {status}). No se generó ningún borrador.",
        "models_unavailable": (
            "Los modelos de Gemini que se probaron no estaban disponibles (HTTP 404). No se generó ningún borrador."
        ),
        "timeout": "Se agotó el tiempo de la solicitud a Gemini. No se generó ningún borrador.",
        "rate_limited": (
            "Gemini devolvió un error de cuota o de límite de solicitudes. Revisa la cuota del proyecto o inténtalo "
            "más tarde. No se generó ningún borrador."
        ),
        "upstream_unavailable": (
            "Gemini no está disponible temporalmente. Inténtalo más tarde. No se generó ningún borrador."
        ),
        "bad_request": (
            "Gemini rechazó la solicitud o el tamaño del contenido enviado. Prueba con un currículum más corto "
            "o verifica tu clave de API. No se generó ningún borrador."
        ),
        "failed_precondition": (
            "Gemini rechazó la solicitud porque no se cumplió un requisito previo del proyecto o de la región "
            "(como facturación o elegibilidad del nivel gratuito). No se generó ningún borrador."
        ),
        "conflict": "Gemini canceló la solicitud por un conflicto. Inténtalo de nuevo. No se generó ningún borrador.",
        "unsupported": (
            "Este modelo o función de Gemini no es compatible con el endpoint configurado. "
            "No se generó ningún borrador."
        ),
        "payment_required": (
            "Gemini devolvió HTTP 402 (Pago Requerido). Este proyecto o clave de API requiere créditos prepagados "
            "o facturación activa. No se generó ningún borrador."
        ),
        "invalid_key": (
            "Gemini denegó el acceso. Verifica que tu clave sea válida y tenga permiso para usar la API de Gemini. "
            "No se generó ningún borrador."
        ),
        "output_limit": (
            "Gemini alcanzó su límite de salida antes de terminar. Prueba con un currículum más corto. "
            "No se generó ningún borrador."
        ),
        "safety": (
            "Gemini bloqueó la solicitud o el borrador por su política de seguridad. No se generó ningún borrador."
        ),
        "invalid_response": "Gemini no devolvió un borrador válido con tres secciones.",
        "write_failed": "No se pudo guardar el borrador del currículum.",
        "generated": "Borrador de currículum generado con {model}. Revísalo antes de adoptarlo.",
        "title": "Borrador de currículum y estrategia profesional",
        "model": "Modelo de Gemini: `{model}`",
        "numbers": "⚠ Números por verificar: {numbers}",
        "section_resume": "Borrador de currículum",
        "section_keywords": "Matriz de palabras clave y habilidades",
        "section_tips": "Recomendaciones de búsqueda y posicionamiento",
        "no_preview": "No hay una vista previa del borrador de currículum para aplicar.",
        "invalid_preview": "La vista previa no contiene una sección de currículum válida. Genera un nuevo borrador.",
        "adoption_failed": "No se pudo guardar el borrador de currículum como tu perfil activo.",
        "adopted": "Solo se guardó la sección del currículum como tu perfil activo.",
    },
}

PRIVACY_STRINGS = {
    "en-US": {
        "privacy_guard_abort": (
            "Privacy guard: GitHub did not confirm a private repository. Run stopped before loading private "
            "data. Check repository visibility and GITHUB_TOKEN access."
        ),
        "privacy_guard_setup": (
            "Privacy guard: Cannot confirm a private GitHub origin. Clone your private copy and configure GitHub "
            "credentials before running setup."
        ),
    },
    "pt-BR": {
        "privacy_guard_abort": (
            "Proteção de privacidade: o GitHub não confirmou um repositório privado. A execução foi interrompida "
            "antes de carregar dados privados. Verifique a visibilidade e o acesso de GITHUB_TOKEN."
        ),
        "privacy_guard_setup": (
            "Proteção de privacidade: não foi possível confirmar uma origem privada no GitHub. Clone sua cópia "
            "privada e configure as credenciais do GitHub antes de continuar."
        ),
    },
    "es-MX": {
        "privacy_guard_abort": (
            "Protección de privacidad: GitHub no confirmó un repositorio privado. La ejecución se detuvo antes "
            "de cargar datos privados. Verifica la visibilidad y el acceso de GITHUB_TOKEN."
        ),
        "privacy_guard_setup": (
            "Protección de privacidad: no se pudo confirmar un origen privado en GitHub. Clona tu copia privada "
            "y configura las credenciales de GitHub antes de continuar."
        ),
    },
}

WIZARD_SECURITY_STRINGS = {
    "en-US": {
        "setup_open_terminal_link": "Open the setup link printed in your terminal.",
        "setup_save_failed": "Could not save your settings. Check the setup link and try again.",
    },
    "pt-BR": {
        "setup_open_terminal_link": "Abra o link de configuração exibido no terminal.",
        "setup_save_failed": (
            "Não foi possível salvar suas configurações. Confira o link de configuração e tente novamente."
        ),
    },
    "es-MX": {
        "setup_open_terminal_link": "Abre el enlace de configuración que aparece en tu terminal.",
        "setup_save_failed": (
            "No se pudo guardar tu configuración. Revisa el enlace de configuración y vuelve a intentarlo."
        ),
    },
}

STRINGS = {
    "en-US": {
        "title": "AI Job Radar — Guided Setup",
        "warn": (
            "Privacy by Design: Use a PRIVATE repository. Emails, phones, IDs, addresses, and personal links are "
            "automatically stripped."
        ),
        "step_tpl": "Step {n} of 3",
        "pct_tpl": "{p}% completed",
        "s1": "1. Professional Profile",
        "cv": "Resume PDF (required)",
        "cv_opt": "Resume PDF (optional — already loaded)",
        "h_cv": "Up to 5 MiB and 15 pages. For example, a PDF exported from your LinkedIn profile.",
        "gr": "Growth / Achievements file (optional)",
        "h_gr": "Accepts .pdf, .md, or .txt up to 5 MiB. Growth PDFs can have up to 40 pages.",
        "s2": "2. Career Track, Roles, Region & Schedule",
        "preset": "Career track preset",
        "p_auto": "Auto-Detected from Resume (Recommended)",
        "p_sup": "Tech Support / SRE / Escalation",
        "p_swe": "Software Engineering / DevOps",
        "p_sec": "Cybersecurity / Cloud Security / SecOps",
        "p_gen": "General Remote Tech / Product",
        "roles": "Target roles (comma-separated)",
        "geo": "Preferred remote region",
        "h_geo": "e.g., Worldwide, Global, Americas, US, Europe.",
        "freq": "Search schedule",
        "f1": "Once daily",
        "f2": "Twice daily",
        "f12": "Every two hours",
        "fw": "Weekly",
        "utc": "Your local UTC offset (fixed; adjust for daylight saving time)",
        "utc_invalid": "Enter a UTC offset between -12 and +14, for example UTC+5:30.",
        "schedule_label": "{name}: {utc} UTC | Local ({offset}): {local}",
        "win_s": "Earliest Shift Start",
        "win_e": "Latest Shift End",
        "h_win": "Availability boundaries (not shift length): e.g., willing to start from 06:00 and wrap up by 22:00.",
        "s3": "3. Notification Channel & AI Audit",
        "chan": "Notification channel",
        "c_tg": "Telegram (Recommended — @BotFather + @userinfobot)",
        "c_em": "Email (Gmail via App Password)",
        "gem": "Gemini API Key (Required — powers Weekly AI Role Discovery & Audit)",
        "h_gem": "Powers automated weekly discovery of compatible roles and ATS boards via Gemini.",
        "run": "Trigger immediate cloud run after saving",
        "next2": "Next: Target & Schedule →",
        "next3": "Next: Notifications →",
        "prev": "← Back",
        "save": "Save & Test",
        "saving": "Saving & testing...",
        "help": "Help: How to get Telegram Token, Chat ID, Gmail App Password, or Gemini Key",
        "credits": "Built by Alexandre Pezzini • Free to share and adapt with attribution",
        "chat_schedule_saved": (
            "Schedule preference saved: {freq}. To apply it, manually replace the cron line in "
            ".github/workflows/job_monitor.yml with:\n{cron}\nUTC time: {utc}\nLocal time ({offset}): {local}."
        ),
        "chat_monday": "Monday at {times}",
        "chat_tuesday": "Tuesday at {times}",
        "chat_command_failed": "The command could not be completed. Check the workflow run for details.",
        "chat_resume_generated": (
            "Résumé draft generated as optimized_resume_suggestion.md in the workflow run. The draft is not "
            "sent to Telegram."
        ),
        "chat_resume_failed": (
            "Could not generate the résumé draft. Check that the Gemini key and sanitized résumé are configured."
        ),
        "chat_update_manual": (
            "Automatic code updates are disabled. Review the official releases and apply any updates manually: {url}"
        ),
    },
    "pt-BR": {
        "title": "AI Job Radar — Configuracao Guiada",
        "warn": (
            "Privacy by Design: Use repositorio PRIVATE. E-mail, telefone, CPF, enderecos e links pessoais sao "
            "removidos automaticamente."
        ),
        "step_tpl": "Etapa {n} de 3",
        "pct_tpl": "{p}% concluido",
        "s1": "1. Perfil Profissional",
        "cv": "Curriculo em PDF (obrigatorio)",
        "cv_opt": "Curriculo em PDF (opcional — ja carregado)",
        "h_cv": "Até 5 MiB e 15 páginas. Ex.: PDF exportado do seu perfil no LinkedIn.",
        "gr": "Documento de Growth / Realizacoes (opcional)",
        "h_gr": "Aceita .pdf, .md ou .txt de até 5 MiB. PDFs de Growth podem ter até 40 páginas.",
        "s2": "2. Trilha de Carreira, Cargos, Regiao e Frequencia",
        "preset": "Trilha de carreira (preset de filtros)",
        "p_auto": "Detectada automaticamente pelo currículo (recomendado)",
        "p_sup": "Suporte técnico / SRE / Escalonamento",
        "p_swe": "Engenharia de Software / DevOps",
        "p_sec": "Cibersegurança / Cloud Security / SecOps",
        "p_gen": "Geral Remoto Tech / Produto",
        "roles": "Cargos-alvo (separados por virgula)",
        "geo": "Regiao remota desejada",
        "h_geo": "Ex: Brazil, Latin America, Worldwide, Global.",
        "freq": "Periodicidade das buscas",
        "f1": "Uma vez ao dia",
        "f2": "Duas vezes ao dia",
        "f12": "A cada duas horas",
        "fw": "Semanal",
        "utc": "Seu deslocamento UTC local (fixo; ajuste para o horário de verão)",
        "utc_invalid": "Informe um deslocamento UTC entre -12 e +14, como UTC+5:30.",
        "schedule_label": "{name}: {utc} UTC | Horário local ({offset}): {local}",
        "win_s": "Inicio Mais Cedo Aceito",
        "win_e": "Fim Mais Tarde Aceito",
        "h_win": (
            "Janela de disponibilidade (nao e jornada de 16h): ex. topa comecar a partir das 06:00 e encerrar "
            "ate as 22:00."
        ),
        "s3": "3. Canal de Alerta e Auditoria IA",
        "chan": "Onde deseja receber as vagas?",
        "c_tg": "Telegram (Recomendado — @BotFather + @userinfobot)",
        "c_em": "E-mail (Gmail via Senha de App)",
        "gem": "Gemini API Key (Obrigatoria — ativa Descoberta Semanal de Cargos & Auditoria IA)",
        "h_gem": "Analisa vagas semanalmente via Gemini para sugerir novos cargos compativeis e boards ATS.",
        "run": "Forcar execucao imediata na nuvem apos salvar",
        "next2": "Proximo: Alvo e Frequencia →",
        "next3": "Proximo: Notificacoes →",
        "prev": "← Anterior",
        "save": "Salvar e Testar",
        "saving": "Salvando e testando...",
        "help": "Ajuda: Como gerar Token Telegram, Chat ID, Senha de App Gmail ou Chave Gemini",
        "credits": "Desenvolvido por Alexandre Pezzini • Distribuicao livre mediante creditos",
        "chat_schedule_saved": (
            "Preferência de frequência salva: {freq}. Para aplicá-la, substitua manualmente a linha de cron em "
            ".github/workflows/job_monitor.yml por:\n{cron}\nHorário UTC: {utc}\nHorário local ({offset}): {local}."
        ),
        "chat_monday": "segunda-feira às {times}",
        "chat_tuesday": "terça-feira às {times}",
        "chat_command_failed": (
            "Não foi possível concluir o comando. Consulte a execução do fluxo de trabalho para mais detalhes."
        ),
        "chat_resume_generated": (
            "Rascunho de currículo gerado como optimized_resume_suggestion.md na execução do fluxo de "
            "trabalho. O rascunho não é enviado ao Telegram."
        ),
        "chat_resume_failed": (
            "Não foi possível gerar o rascunho de currículo. Verifique a configuração da chave do Gemini e "
            "do currículo sanitizado."
        ),
        "chat_update_manual": (
            "As atualizações automáticas de código estão desativadas. Revise as versões oficiais e aplique as "
            "atualizações manualmente: {url}"
        ),
    },
    "es-MX": {
        "title": "AI Job Radar — Configuracion Guiada",
        "warn": (
            "Privacy by Design: Usa un repositorio PRIVATE. Correos, telefonos, identificaciones, direcciones y "
            "enlaces personales se eliminan automaticamente."
        ),
        "step_tpl": "Paso {n} de 3",
        "pct_tpl": "{p}% completado",
        "s1": "1. Perfil Profesional",
        "cv": "Curriculum en PDF (obligatorio)",
        "cv_opt": "Curriculum en PDF (opcional — ya cargado)",
        "h_cv": "Hasta 5 MiB y 15 páginas. P. ej., un PDF exportado desde tu perfil de LinkedIn.",
        "gr": "Archivo de Logros / Growth (opcional)",
        "h_gr": "Acepta .pdf, .md o .txt de hasta 5 MiB. Los PDF de Growth pueden tener hasta 40 páginas.",
        "s2": "2. Area Profesional, Puestos, Region y Frecuencia",
        "preset": "Área profesional (perfil de filtros)",
        "p_auto": "Detectada automáticamente a partir del currículum (recomendado)",
        "p_sup": "Soporte técnico / SRE / Escalamiento",
        "p_swe": "Ingeniería de software / DevOps",
        "p_sec": "Ciberseguridad / Cloud Security / SecOps",
        "p_gen": "General Remoto Tech / Producto",
        "roles": "Puestos objetivo (separados por coma)",
        "geo": "Region remota deseada",
        "h_geo": "Ej: Mexico, Latin America, Worldwide, Global.",
        "freq": "Frecuencia de busqueda",
        "f1": "Una vez al día",
        "f2": "Dos veces al día",
        "f12": "Cada dos horas",
        "fw": "Semanal",
        "utc": "Tu desfase local respecto a UTC (fijo; ajústalo para el horario de verano)",
        "utc_invalid": "Ingresa un desfase UTC entre -12 y +14, por ejemplo UTC+5:30.",
        "schedule_label": "{name}: {utc} UTC | Hora local ({offset}): {local}",
        "win_s": "Inicio Mas Temprano",
        "win_e": "Fin Mas Tardio",
        "h_win": (
            "Ventana de disponibilidad (no es turno de 16h): ej. aceptar iniciar desde las 06:00 y terminar "
            "hasta las 22:00."
        ),
        "s3": "3. Canal de Alerta y Auditoria IA",
        "chan": "Canal de notificacion",
        "c_tg": "Telegram (Recomendado — @BotFather + @userinfobot)",
        "c_em": "Correo (Gmail via Contrasena de Aplicacion)",
        "gem": "Gemini API Key (Obligatoria — activa Descubrimiento Semanal de Puestos y Auditoria IA)",
        "h_gem": "Analiza vacantes semanalmente con Gemini para sugerir nuevos puestos compatibles y portales ATS.",
        "run": "Ejecutar busqueda inmediata en la nube al guardar",
        "next2": "Siguiente: Puestos y Frecuencia →",
        "next3": "Siguiente: Notificaciones →",
        "prev": "← Anterior",
        "save": "Guardar y Probar",
        "saving": "Guardando y probando...",
        "help": "Ayuda: Como obtener Token de Telegram, Chat ID, Contrasena Gmail o Clave Gemini",
        "credits": "Desarrollado por Alexandre Pezzini • Distribucion libre manteniendo creditos",
        "chat_schedule_saved": (
            "Preferencia de frecuencia guardada: {freq}. Para aplicarla, reemplaza manualmente la línea de cron "
            "en .github/workflows/job_monitor.yml por:\n{cron}\nHora UTC: {utc}\nHora local ({offset}): {local}."
        ),
        "chat_monday": "lunes a las {times}",
        "chat_tuesday": "martes a las {times}",
        "chat_command_failed": (
            "No se pudo completar el comando. Consulta la ejecución del flujo de trabajo para más detalles."
        ),
        "chat_resume_generated": (
            "Se generó el borrador de currículum como optimized_resume_suggestion.md en la ejecución del "
            "flujo de trabajo. El borrador no se envía por Telegram."
        ),
        "chat_resume_failed": (
            "No se pudo generar el borrador de currículum. Revisa la configuración de la clave de Gemini y "
            "del currículum saneado."
        ),
        "chat_update_manual": (
            "Las actualizaciones automáticas de código están desactivadas. Revisa las versiones oficiales y "
            "aplica las actualizaciones manualmente: {url}"
        ),
    },
}

CHATOPS_STRINGS = {
    "en-US": {
        "chat_usage": "Expected format: {usage}",
        "chat_help": "Commands:\n{examples}",
        "chat_status": (
            "Status:\nPreset: {preset}\nRoles: {roles}\nRegion: {region}\nSchedule: {schedule}\n"
            "Minimum salary: USD {usd} | BRL {brl}\nMinimum fit: {fit}% | Maximum age: {age} days\n"
            "UTC: {offset} | Availability: {start:02d}:00-{end:02d}:00\n"
            "Senior only: {senior} | LinkedIn companies: {network}"
        ),
        "chat_unset": "Not set",
        "chat_on": "On",
        "chat_off": "Off",
        "chat_search_requested": "Job search requested.",
        "chat_audit_requested": "Weekly audit requested.",
        "chat_dispatch_failed": "Could not start the workflow.",
        "chat_setting_saved": "{field} updated: {value}",
        "chat_setting_preset": "Preset",
        "chat_setting_roles": "Roles",
        "chat_setting_region": "Region",
        "chat_setting_salary_usd": "Minimum salary (USD)",
        "chat_setting_salary_brl": "Minimum salary (BRL)",
        "chat_setting_fit": "Minimum fit",
        "chat_setting_age": "Maximum job age (days)",
        "chat_setting_timezone": "UTC offset",
        "chat_setting_hours": "Availability",
        "chat_setting_senior": "Senior only",
        "chat_daily_limit": "This command can be used once every 24 hours.",
        "chat_hourly_limit": "Limit reached: 10 state-changing commands per hour. Try again later.",
        "chat_no_pending_roles": "No role suggestions are pending.",
        "chat_invalid_proposal": "A selected suggestion is invalid or already present. No roles were changed.",
        "chat_roles_accepted": "Role suggestions added: {count}. All previous titles were kept.",
        "chat_roles_rejected": "Role suggestions rejected. Your titles were not changed.",
    },
    "pt-BR": {
        "chat_usage": "Formato esperado: {usage}",
        "chat_help": "Comandos:\n{examples}",
        "chat_status": (
            "Configurações:\nPerfil: {preset}\nCargos: {roles}\nRegião: {region}\nFrequência: {schedule}\n"
            "Salário mínimo: USD {usd} | BRL {brl}\nAderência mínima: {fit}% | Idade máxima da vaga: {age} dias\n"
            "UTC: {offset} | Disponibilidade: {start:02d}:00-{end:02d}:00\n"
            "Apenas sênior: {senior} | Empresas do LinkedIn: {network}"
        ),
        "chat_unset": "Não definido",
        "chat_on": "Ativado",
        "chat_off": "Desativado",
        "chat_search_requested": "Busca de vagas solicitada.",
        "chat_audit_requested": "Auditoria semanal solicitada.",
        "chat_dispatch_failed": "Não foi possível iniciar o fluxo de trabalho.",
        "chat_setting_saved": "Configuração salva ({field}): {value}",
        "chat_setting_preset": "Perfil",
        "chat_setting_roles": "Cargos",
        "chat_setting_region": "Região",
        "chat_setting_salary_usd": "Salário mínimo (USD)",
        "chat_setting_salary_brl": "Salário mínimo (BRL)",
        "chat_setting_fit": "Aderência mínima",
        "chat_setting_age": "Idade máxima da vaga (dias)",
        "chat_setting_timezone": "Diferença em relação ao UTC",
        "chat_setting_hours": "Disponibilidade",
        "chat_setting_senior": "Apenas sênior",
        "chat_daily_limit": "Este comando só pode ser usado uma vez a cada 24 horas.",
        "chat_hourly_limit": "Limite de 10 comandos que alteram o estado por hora. Tente novamente mais tarde.",
        "chat_no_pending_roles": "Não há sugestões de cargos pendentes.",
        "chat_invalid_proposal": "Uma sugestão selecionada é inválida ou já existe. Nenhum cargo foi alterado.",
        "chat_roles_accepted": "Sugestões de cargos adicionadas: {count}. Todos os cargos anteriores foram mantidos.",
        "chat_roles_rejected": "Sugestões de cargos rejeitadas. Seus cargos não foram alterados.",
    },
    "es-MX": {
        "chat_usage": "Formato esperado: {usage}",
        "chat_help": "Comandos:\n{examples}",
        "chat_status": (
            "Configuración:\nPerfil: {preset}\nPuestos: {roles}\nRegión: {region}\nFrecuencia: {schedule}\n"
            "Salario mínimo: USD {usd} | BRL {brl}\nAfinidad mínima: {fit}% | Antigüedad máxima: {age} días\n"
            "UTC: {offset} | Disponibilidad: {start:02d}:00-{end:02d}:00\n"
            "Solo sénior: {senior} | Empresas de LinkedIn: {network}"
        ),
        "chat_unset": "Sin definir",
        "chat_on": "Activado",
        "chat_off": "Desactivado",
        "chat_search_requested": "Se solicitó la búsqueda de vacantes.",
        "chat_audit_requested": "Se solicitó la auditoría semanal.",
        "chat_dispatch_failed": "No se pudo iniciar el flujo de trabajo.",
        "chat_setting_saved": "Configuración guardada ({field}): {value}",
        "chat_setting_preset": "Perfil",
        "chat_setting_roles": "Puestos",
        "chat_setting_region": "Región",
        "chat_setting_salary_usd": "Salario mínimo (USD)",
        "chat_setting_salary_brl": "Salario mínimo (BRL)",
        "chat_setting_fit": "Afinidad mínima",
        "chat_setting_age": "Antigüedad máxima de la vacante (días)",
        "chat_setting_timezone": "Diferencia respecto a UTC",
        "chat_setting_hours": "Disponibilidad",
        "chat_setting_senior": "Solo sénior",
        "chat_daily_limit": "Este comando solo se puede usar una vez cada 24 horas.",
        "chat_hourly_limit": "Límite de 10 comandos que cambian el estado por hora. Intenta de nuevo más tarde.",
        "chat_no_pending_roles": "No hay sugerencias de puestos pendientes.",
        "chat_invalid_proposal": "Una sugerencia seleccionada no es válida o ya existe. No se modificaron los puestos.",
        "chat_roles_accepted": (
            "Sugerencias de puestos agregadas: {count}. Se conservaron todos los puestos anteriores."
        ),
        "chat_roles_rejected": "Sugerencias de puestos rechazadas. No se modificaron tus puestos.",
    },
}

for locale, translations in CHATOPS_STRINGS.items():
    STRINGS[locale].update(translations)

CHATOPS_UX_STRINGS = {
    "en-US": {
        "chat_help": "Command examples:\n{examples}\n\nTo review releases, start with /update, then send {confirm}.",
        "chat_example_roles": "Cloud Security, SRE",
        "chat_example_region": "Worldwide",
        "chat_update_prompt": "Send {confirm} within 10 minutes for the official release review link.",
        "chat_update_pending": "A request is already pending. Send {confirm} before the original 10 minutes expire.",
        "chat_update_expired": "No active confirmation. Send /update to start again.",
        "chat_update_usage": "/update or {confirm}",
        "chat_settings_extra": "Language: {language} | Notifications: {channel} | Gemini: {ai}",
        "chat_channel_email": "Email",
        "chat_menu_settings": "Show current preferences without secrets",
        "chat_menu_update": "Confirm to review official releases manually",
        "cli_language_prompt": "Language / Idioma: [1] English | [2] Português | [3] Español: ",
    },
    "pt-BR": {
        "chat_help": (
            "Exemplos de comandos:\n{examples}\n\nPara revisar versões, envie /update e depois {confirm}."
        ),
        "chat_example_roles": "Segurança em Nuvem, SRE",
        "chat_example_region": "América Latina",
        "chat_update_prompt": "Envie {confirm} em até 10 minutos para receber o link das versões oficiais.",
        "chat_update_pending": "Já há um pedido pendente. Envie {confirm} antes de terminar o prazo de 10 minutos.",
        "chat_update_expired": "Não há confirmação ativa. Envie /update para começar de novo.",
        "chat_update_usage": "/update ou {confirm}",
        "chat_settings_extra": "Idioma: {language} | Notificações: {channel} | Gemini: {ai}",
        "chat_channel_email": "E-mail",
        "cli_language_prompt": "Language / Idioma: [1] English | [2] Português | [3] Español: ",
    },
    "es-MX": {
        "chat_help": "Ejemplos de comandos:\n{examples}\n\nPara revisar versiones, envía /update y luego {confirm}.",
        "chat_example_roles": "Seguridad en la Nube, SRE",
        "chat_example_region": "Latinoamérica",
        "chat_update_prompt": "Envía {confirm} en un plazo de 10 minutos para recibir el enlace oficial.",
        "chat_update_pending": "Ya hay una solicitud pendiente. Envía {confirm} antes de que venza el plazo.",
        "chat_update_expired": "No hay una confirmación activa. Envía /update para empezar de nuevo.",
        "chat_update_usage": "/update o {confirm}",
        "chat_settings_extra": "Idioma: {language} | Notificaciones: {channel} | Gemini: {ai}",
        "chat_channel_email": "Correo electrónico",
        "cli_language_prompt": "Language / Idioma: [1] English | [2] Português | [3] Español: ",
    },
}

for locale, translations in CHATOPS_UX_STRINGS.items():
    STRINGS[locale].update(translations)


JOB_ALERT_LABELS = {
    "en-US": {
        "heading": "New job match ({score}% match)",
        "company": "Company", "role": "Role", "location": "Location", "salary": "Salary",
        "disclosed": "Listed company",
        "undisclosed_staffing": "End employer may be undisclosed",
        "glassdoor": "Learn more about the company (Glassdoor)",
        "company_search": "Learn more about the company (search)",
        "skills": "Top matching skills", "gaps": "Skills to review", "none": "None identified",
        "referrals": "LinkedIn connections at this company: {count}", "apply": "Apply now",
    },
    "pt-BR": {
        "heading": "Nova vaga compatível ({score}% de aderência)",
        "company": "Empresa", "role": "Cargo", "location": "Localização", "salary": "Salário",
        "disclosed": "Empresa anunciada",
        "undisclosed_staffing": "O empregador final pode não ter sido divulgado",
        "glassdoor": "Saiba mais sobre a empresa (Glassdoor)",
        "company_search": "Saiba mais sobre a empresa (pesquisa)",
        "skills": "Principais competências compatíveis",
        "gaps": "Competências a revisar",
        "none": "Nenhuma identificada",
        "referrals": "Conexões no LinkedIn nesta empresa: {count}", "apply": "Candidate-se",
    },
    "es-MX": {
        "heading": "Nueva vacante compatible ({score}% de afinidad)",
        "company": "Empresa", "role": "Puesto", "location": "Ubicación", "salary": "Salario",
        "disclosed": "Empresa anunciada",
        "undisclosed_staffing": "Es posible que no se indique el empleador final",
        "glassdoor": "Conoce más sobre la empresa (Glassdoor)",
        "company_search": "Conoce más sobre la empresa (búsqueda)",
        "skills": "Principales habilidades compatibles",
        "gaps": "Habilidades por revisar",
        "none": "Ninguna identificada",
        "referrals": "Conexiones en LinkedIn en esta empresa: {count}", "apply": "Postúlate",
    },
}


MONITOR_STRINGS = {
    "en-US": {
        "salary_meets": "{amount} (estimate meets your minimum)",
        "salary_below": "{amount} (estimate below your minimum)",
        "salary_unknown": "Unknown (not disclosed or not comparable)",
        "health": "No jobs from these sources for 3 scans or more: {sources}",
        "health_heading": "Source health",
        "health_table": "| Source | Jobs | Errors | Consecutive empty scans |",
        "rate_heading": "Rate limits",
        "none": "None",
        "digest_heading": "Additional job matches",
        "overflow": "+{count} more matches. Open your job digest: {url}",
        "deferred": "+{count} more matches could not be included. They were not marked as seen.",
        "no_matches": "Scan completed. No new matches. Checked {count} postings.",
        "delivery_failed": "Could not deliver {count} job matches. They were not marked as seen.",
        "partial_batch_coverage": (
            "Partial batch coverage: {completed}/{expected} ingest batches completed for cycle {cycle} "
            "(missing: {missing})."
        ),
    },
    "pt-BR": {
        "salary_meets": "{amount} (estimativa atende ao seu mínimo)",
        "salary_below": "{amount} (estimativa abaixo do seu mínimo)",
        "salary_unknown": "Desconhecido (não informado ou não comparável)",
        "health": "Fontes sem vagas há 3 buscas ou mais: {sources}",
        "health_heading": "Status das fontes",
        "health_table": "| Fonte | Vagas | Erros | Buscas consecutivas sem vagas |",
        "rate_heading": "Limites de requisições",
        "none": "Nenhum",
        "digest_heading": "Mais vagas compatíveis",
        "overflow": "+{count} vagas compatíveis. Abra seu resumo de vagas: {url}",
        "deferred": "Não foi possível incluir mais {count} vagas. Elas não foram marcadas como vistas.",
        "no_matches": "Busca concluída. Nenhuma nova vaga compatível. {count} anúncios verificados.",
        "delivery_failed": "Não foi possível enviar {count} vagas. Elas não foram marcadas como vistas.",
        "partial_batch_coverage": (
            "Cobertura parcial de lotes: {completed}/{expected} lotes de coleta concluídos no ciclo {cycle} "
            "(ausentes: {missing})."
        ),
    },
    "es-MX": {
        "salary_meets": "{amount} (la estimación alcanza tu mínimo)",
        "salary_below": "{amount} (la estimación queda por debajo de tu mínimo)",
        "salary_unknown": "Desconocido (no informado o no comparable)",
        "health": "Fuentes sin vacantes durante 3 búsquedas o más: {sources}",
        "health_heading": "Estado de las fuentes",
        "health_table": "| Fuente | Vacantes | Errores | Búsquedas consecutivas sin vacantes |",
        "rate_heading": "Límites de solicitudes",
        "none": "Ninguno",
        "digest_heading": "Más vacantes compatibles",
        "overflow": "+{count} vacantes compatibles. Abre tu resumen de vacantes: {url}",
        "deferred": "No se pudieron incluir otras {count} vacantes. No se marcaron como vistas.",
        "no_matches": "Búsqueda completada. No hay nuevas coincidencias. Se revisaron {count} anuncios.",
        "delivery_failed": "No se pudieron enviar {count} vacantes. No se marcaron como vistas.",
        "partial_batch_coverage": (
            "Cobertura parcial de lotes: {completed}/{expected} lotes de recolección completados en el ciclo {cycle} "
            "(faltantes: {missing})."
        ),
    },
}


SCAN_DIAGNOSTIC_LABELS = {
    "en-US": {
        "diagnostics": "Scan diagnostics & skill gaps",
        "fetched": "Fetched",
        "unique": "Unique postings",
        "passed_age": "Passed age limit",
        "passed_mandatory": "Passed mandatory filters",
        "met_threshold": "Met fit threshold",
        "top_rejections": "Top mandatory rejection reasons",
        "top_demanded_skills": "Top demanded skills",
        "top_skill_gaps": "Top skill gaps",
        "role_scope": "Outside target role scope",
        "excluded_title": "Excluded job title",
        "technical_anchors": "Missing domain technical anchors",
        "blocked_location": "Blocked location",
        "visa": "Visa or citizenship restriction",
        "hybrid": "Hybrid or on-site",
        "remote_indicator": "No explicit remote indicator",
        "remote_region": "Outside allowed remote regions",
        "availability": "Outside availability window",
        "other": "Other mandatory filter",
    },
    "pt-BR": {
        "diagnostics": "Diagnóstico da busca e lacunas de habilidades",
        "fetched": "Coletadas",
        "unique": "Vagas únicas",
        "passed_age": "Dentro do limite de idade",
        "passed_mandatory": "Passaram pelos filtros obrigatórios",
        "met_threshold": "Atingiram o mínimo de compatibilidade",
        "top_rejections": "Principais motivos de rejeição",
        "top_demanded_skills": "Habilidades mais solicitadas",
        "top_skill_gaps": "Principais lacunas de habilidades",
        "role_scope": "Fora do escopo de cargos-alvo",
        "excluded_title": "Título da vaga excluído",
        "technical_anchors": "Sem termos técnicos da área",
        "blocked_location": "Localização bloqueada",
        "visa": "Restrição de visto ou cidadania",
        "hybrid": "Híbrido ou presencial",
        "remote_indicator": "Sem indicação explícita de trabalho remoto",
        "remote_region": "Fora das regiões remotas permitidas",
        "availability": "Fora do horário disponível",
        "other": "Outro filtro obrigatório",
    },
    "es-MX": {
        "diagnostics": "Diagnóstico de búsqueda y brechas de habilidades",
        "fetched": "Recopiladas",
        "unique": "Vacantes únicas",
        "passed_age": "Dentro del límite de antigüedad",
        "passed_mandatory": "Pasaron los filtros obligatorios",
        "met_threshold": "Alcanzaron el mínimo de compatibilidad",
        "top_rejections": "Principales motivos de rechazo",
        "top_demanded_skills": "Habilidades más solicitadas",
        "top_skill_gaps": "Principales brechas de habilidades",
        "role_scope": "Fuera del alcance de puestos objetivo",
        "excluded_title": "Título de vacante excluido",
        "technical_anchors": "Sin términos técnicos del área",
        "blocked_location": "Ubicación bloqueada",
        "visa": "Restrición de visa o ciudadanía",
        "hybrid": "Híbrido o presencial",
        "remote_indicator": "Sin indicación explícita de trabajo remoto",
        "remote_region": "Fuera de las regiones remotas permitidas",
        "availability": "Fuera del horario disponible",
        "other": "Otro filtro obligatorio",
    },
}


CAREER_DISCOVERY_LABELS = {
    "en-US": ("Company discovery", "Promoted to ATS", "Promoted to JSON-LD", "Paused for one week", "None"),
    "pt-BR": (
        "Descoberta de empresas", "Adicionadas a ATS", "Adicionadas via JSON-LD", "Pausadas por uma semana", "Nenhuma",
    ),
    "es-MX": (
        "Descubrimiento de empresas", "Añadidas a ATS", "Añadidas vía JSON-LD", "En pausa por una semana", "Ninguna",
    ),
}

BOARD_HEALTH_LABELS = {
    "en-US": {
        "heading": "Catalog Board Health & Self-Healing Relocation",
        "checked": "Flagged or due boards checked: {count}",
        "recovered": "Recovered on re-probe: {count}",
        "relocated": "Relocated to verified board: {count}",
        "rate_limited": "Preserved on HTTP 429 rate limit: {count}",
        "quarantined": "Placed on 30-day quarantine: {count}",
        "active": "Total active catalog boards: {count}",
        "events_heading": "Relocation events",
        "no_events": "No relocation or quarantine events this run.",
        "telegram_line": "Catalog boards: {active} active | {relocated} relocated | {quarantined} quarantined",
    },
    "pt-BR": {
        "heading": "Saúde dos Portais e Auto-Relocação do Catálogo",
        "checked": "Portais verificados nesta varredura: {count}",
        "recovered": "Recuperados na rechecagem: {count}",
        "relocated": "Relocados para novo endereço verificado: {count}",
        "rate_limited": "Preservados em HTTP 429 (sem falso bloqueio): {count}",
        "quarantined": "Em quarentena de 30 dias: {count}",
        "active": "Total de portais ativos no catálogo: {count}",
        "events_heading": "Eventos de relocação",
        "no_events": "Nenhum evento de relocação ou quarentena nesta execução.",
        "telegram_line": "Portais do catálogo: {active} ativos | {relocated} relocados | {quarantined} em quarentena",
    },
    "es-MX": {
        "heading": "Salud de Portales y Autorreubicación del Catálogo",
        "checked": "Portales revisados en este barrido: {count}",
        "recovered": "Recuperados al volver a verificar: {count}",
        "relocated": "Reubicados a nueva dirección verificada: {count}",
        "rate_limited": "Conservados ante HTTP 429 (límite de tasa): {count}",
        "quarantined": "En cuarentena de 30 días: {count}",
        "active": "Total de portales activos en el catálogo: {count}",
        "events_heading": "Eventos de reubicación",
        "no_events": "No hubo eventos de reubicación o cuarentena en esta ejecución.",
        "telegram_line": (
            "Portales del catálogo: {active} activos | {relocated} reubicados | {quarantined} en cuarentena"
        ),
    },
}


JOB_LINK_HELP = {
    "en-US": "This tool cannot fetch a job link. Paste the job description instead. Some sites require sign-in.",
    "pt-BR": "Esta ferramenta não abre links de vagas. Cole a descrição da vaga. Alguns sites exigem login.",
    "es-MX": "No se pueden abrir enlaces aquí. Pega la descripción. Algunos sitios requieren iniciar sesión."
}


COACH_COPY = {
    "en-US": ("Include a recognized job skill such as Python or SQL.",
              "Send this interview prompt to Gemini? [y/N] ", "Check GEMINI_API_KEY and the response."),
    "pt-BR": ("Inclua uma habilidade reconhecida na vaga, como Python ou SQL.",
              "Enviar esta solicitação de entrevista ao Gemini? [s/N] ", "Verifique GEMINI_API_KEY e a resposta."),
    "es-MX": ("Incluye una habilidad reconocida en la vacante, como Python o SQL.",
              "¿Enviar esta solicitud de entrevista a Gemini? [s/N] ", "Verifica GEMINI_API_KEY y la respuesta."),
}

SIMULATOR_COPY: dict[str, dict[str, Any]] = {
    "en-US": {
        "disclaimer": (
            "Independent AI practice simulation using your own Gemini API key. "
            "Not affiliated with, endorsed by, or calibrated to any employer. "
            "BARS bands are educational heuristics and do not predict real hiring outcomes."
        ),
        "confirm": "Acknowledge disclaimer and start interactive simulation? [y/N] ",
        "need_skills": "Include a recognized technical or role skill (such as Python, SQL, Splunk, or Linux).",
        "key_error": "Check GEMINI_API_KEY and the response.",
        "stage_recruiter": "Stage 1/2 · Tech Recruiter Screen",
        "stage_technical": "Stage 2/2 · Technical Interviewer",
        "transition": "Stage 1 complete. Moving to Stage 2 (Technical Interviewer with probing & STAR).",
        "prompt_hint": "Type your answer (or /finish to evaluate now, /quit to exit): ",
        "scorecard_heading": "BARS Interview Assessment (Unofficial Heuristic)",
        "overall_label": "Overall BARS band",
        "partial_note": "Evaluation generated from {turns} answered turn(s).",
        "strengths_heading": "Demonstrated strengths",
        "improvements_heading": "Priority improvement areas",
        "bands": {
            "weak": "1 — Weak (Insufficient evidence)",
            "mixed": "2 — Mixed (Developing)",
            "strong": "3 — Strong (Solid for level)",
            "exceptional": "4 — Exceptional (Reference bar)",
        },
        "competencies": {
            "communication": "Communication & Clarity",
            "technical_depth": "Technical Depth & Accuracy",
            "problem_decomposition": "Problem Decomposition & Trade-offs",
            "star_evidence": "Behavioral Evidence (STAR)",
            "gap_readiness": "Role Gap Readiness",
        },
    },
    "pt-BR": {
        "disclaimer": (
            "Simulação independente de prática com IA usando sua própria chave da API Gemini. "
            "Não é oficial, não tem vínculo, aprovação nem calibração com nenhuma empresa contratante. "
            "As faixas BARS são heurísticas educacionais e não preveem resultados em processos reais."
        ),
        "confirm": "Confirmar ciência do aviso e iniciar simulação interativa? [s/N] ",
        "need_skills": "Inclua uma habilidade técnica ou da vaga reconhecida (como Python, SQL, Splunk ou Linux).",
        "key_error": "Verifique GEMINI_API_KEY e a resposta.",
        "stage_recruiter": "Etapa 1/2 · Recrutador Técnico (Screening)",
        "stage_technical": "Etapa 2/2 · Entrevistador Técnico",
        "transition": "Etapa 1 concluída. Avançando para a Etapa 2 (Entrevistador Técnico com aprofundamento e STAR).",
        "prompt_hint": "Digite sua resposta (ou /finish para avaliar agora, /quit para sair): ",
        "scorecard_heading": "Avaliação de Entrevista BARS (Heurística Não Oficial)",
        "overall_label": "Faixa BARS geral",
        "partial_note": "Avaliação gerada a partir de {turns} turno(s) respondido(s).",
        "strengths_heading": "Pontos fortes comprovados",
        "improvements_heading": "Prioridades de melhoria",
        "bands": {
            "weak": "1 — Fraco (Evidência insuficiente)",
            "mixed": "2 — Misto (Em desenvolvimento)",
            "strong": "3 — Forte (Sólido para o nível)",
            "exceptional": "4 — Excepcional (Referência)",
        },
        "competencies": {
            "communication": "Clareza & Comunicação",
            "technical_depth": "Profundidade Técnica & Precisão",
            "problem_decomposition": "Decomposição de Problemas & Trade-offs",
            "star_evidence": "Evidência Comportamental (STAR)",
            "gap_readiness": "Prontidão para Gaps da Vaga",
        },
    },
    "es-MX": {
        "disclaimer": (
            "Simulación independiente de práctica con IA usando tu propia clave de la API de Gemini. "
            "No es oficial ni tiene vínculo, aval o calibración con ninguna empresa. "
            "Las bandas BARS son heurísticas educativas y no predicen resultados reales de contratación."
        ),
        "confirm": "¿Confirmas el aviso e inicias la simulación interactiva? [s/N] ",
        "need_skills": "Incluye una habilidad técnica o del puesto reconocida (como Python, SQL, Splunk o Linux).",
        "key_error": "Verifica GEMINI_API_KEY y la respuesta.",
        "stage_recruiter": "Etapa 1/2 · Reclutador Técnico",
        "stage_technical": "Etapa 2/2 · Entrevistador Técnico",
        "transition": "Etapa 1 completada. Pasando a la Etapa 2 (Entrevistador Técnico con repreguntas y STAR).",
        "prompt_hint": "Escribe tu respuesta (o /finish para evaluar ahora, /quit para salir): ",
        "scorecard_heading": "Evaluación de Entrevista BARS (Heurística No Oficial)",
        "overall_label": "Banda BARS general",
        "partial_note": "Evaluación generada con {turns} turno(s) respondido(s).",
        "strengths_heading": "Fortalezas demostradas",
        "improvements_heading": "Áreas prioritarias de mejora",
        "bands": {
            "weak": "1 — Débil (Evidencia insuficiente)",
            "mixed": "2 — Mixto (En desarrollo)",
            "strong": "3 — Fuerte (Sólido para el nivel)",
            "exceptional": "4 — Excepcional (Nivel de referencia)",
        },
        "competencies": {
            "communication": "Claridad y Comunicación",
            "technical_depth": "Profundidad Técnica y Precisión",
            "problem_decomposition": "Descomposición de Problemas y Trade-offs",
            "star_evidence": "Evidencia Conductual (STAR)",
            "gap_readiness": "Preparación ante Brechas del Puesto",
        },
    },
}

