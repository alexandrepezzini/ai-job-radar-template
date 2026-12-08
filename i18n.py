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
        "h_cv": "e.g., PDF exported from your LinkedIn profile.",
        "gr": "Growth / Achievements file (optional)",
        "h_gr": "Accepts .pdf, .md, or .txt with recent metrics.",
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
        "f1": "1x daily (09:00)",
        "f2": "2x daily (09:00 & 19:00)",
        "fw": "Weekly (Mondays 09:00)",
        "utc": "Your Local Timezone (UTC)",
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
            ".github/workflows/job_monitor.yml with:\n{cron}\nLocal time (UTC{offset}): {times}."
        ),
        "chat_monday": "Monday at {times}",
        "chat_tuesday": "Tuesday at {times}",
        "chat_command_failed": "The command could not be completed. Check the workflow run for details.",
        "chat_resume_generated": (
            "ATS resume draft generated as optimized_resume_suggestion.md in the workflow run. The draft is not "
            "sent to Telegram."
        ),
        "chat_resume_failed": (
            "Could not generate the ATS resume draft. Check that the Gemini key and sanitized resume are configured."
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
        "h_cv": "Ex: PDF exportado do seu perfil no LinkedIn.",
        "gr": "Documento de Growth / Realizacoes (opcional)",
        "h_gr": "Aceita .pdf, .md ou .txt com metricas recentes.",
        "s2": "2. Trilha de Carreira, Cargos, Regiao e Frequencia",
        "preset": "Trilha de carreira (preset de filtros)",
        "p_auto": "Detectada Automaticamente do Curriculo (Recomendado)",
        "p_sup": "Suporte Tecnico / SRE / Escalonamento",
        "p_swe": "Engenharia de Software / DevOps",
        "p_sec": "Ciberseguranca / Cloud Security / SecOps",
        "p_gen": "Geral Remoto Tech / Produto",
        "roles": "Cargos-alvo (separados por virgula)",
        "geo": "Regiao remota desejada",
        "h_geo": "Ex: Brazil, Latin America, Worldwide, Global.",
        "freq": "Periodicidade das buscas",
        "f1": "1x ao dia (09:00)",
        "f2": "2x ao dia (09:00 e 19:00)",
        "fw": "Semanal (Segundas 09:00)",
        "utc": "Seu Fuso Horario Local (UTC)",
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
            ".github/workflows/job_monitor.yml por:\n{cron}\nHorário local (UTC{offset}): {times}."
        ),
        "chat_monday": "segunda-feira às {times}",
        "chat_tuesday": "terça-feira às {times}",
        "chat_command_failed": (
            "Não foi possível concluir o comando. Consulte a execução do fluxo de trabalho para mais detalhes."
        ),
        "chat_resume_generated": (
            "Rascunho de currículo ATS gerado como optimized_resume_suggestion.md na execução do fluxo de "
            "trabalho. O rascunho não é enviado ao Telegram."
        ),
        "chat_resume_failed": (
            "Não foi possível gerar o rascunho de currículo ATS. Verifique a configuração da chave do Gemini e "
            "do currículo anonimizado."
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
        "h_cv": "Ej: PDF exportado desde tu perfil de LinkedIn.",
        "gr": "Archivo de Logros / Growth (opcional)",
        "h_gr": "Acepta .pdf, .md o .txt con metricas recientes.",
        "s2": "2. Area Profesional, Puestos, Region y Frecuencia",
        "preset": "Area profesional (preset de filtros)",
        "p_auto": "Detectada Automaticamente del Curriculum (Recomendado)",
        "p_sup": "Soporte Tecnico / SRE / Escalamiento",
        "p_swe": "Ingenieria de Software / DevOps",
        "p_sec": "Ciberseguridad / Cloud Security / SecOps",
        "p_gen": "General Remoto Tech / Producto",
        "roles": "Puestos objetivo (separados por coma)",
        "geo": "Region remota deseada",
        "h_geo": "Ej: Mexico, Latin America, Worldwide, Global.",
        "freq": "Frecuencia de busqueda",
        "f1": "1x al dia (09:00)",
        "f2": "2x al dia (09:00 y 19:00)",
        "fw": "Semanal (Lunes 09:00)",
        "utc": "Tu Zona Horaria Local (UTC)",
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
            "en .github/workflows/job_monitor.yml por:\n{cron}\nHora local (UTC{offset}): {times}."
        ),
        "chat_monday": "lunes a las {times}",
        "chat_tuesday": "martes a las {times}",
        "chat_command_failed": (
            "No se pudo completar el comando. Consulta la ejecución del flujo de trabajo para más detalles."
        ),
        "chat_resume_generated": (
            "Se generó el borrador de currículum ATS como optimized_resume_suggestion.md en la ejecución del "
            "flujo de trabajo. El borrador no se envía por Telegram."
        ),
        "chat_resume_failed": (
            "No se pudo generar el borrador de currículum ATS. Revisa la configuración de la clave de Gemini y "
            "del currículum anonimizado."
        ),
        "chat_update_manual": (
            "Las actualizaciones automáticas de código están desactivadas. Revisa las versiones oficiales y "
            "aplica las actualizaciones manualmente: {url}"
        ),
    },
}
