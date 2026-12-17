import {renderStatusBanner} from './status-banner.mjs';
import { publishProfile, repositoryName, verifyRepository } from './github-publication.mjs';
import { dispatchFirstScan, saveNotificationSecrets } from './github-provisioning.mjs';
import { clearSessionKey, getSessionKey, setSessionKey } from './session-keys.mjs';

import {trackFirstScan} from './github-scan-tracking.mjs';

const scanCopy = {
  'en-US': {openActions: 'Open GitHub Actions (new tab)', queued: 'Queued', inProgress: 'In progress', success: 'Completed successfully', failed: 'Completed without success. See GitHub Actions.', unavailable: 'Live status unavailable. Check GitHub Actions before trying again.'},
  'pt-BR': {openActions: 'Abrir GitHub Actions (nova aba)', queued: 'Na fila', inProgress: 'Em andamento', success: 'Concluído com sucesso', failed: 'Concluído sem sucesso. Consulte o GitHub Actions.', unavailable: 'Status ao vivo indisponível. Consulte o GitHub Actions antes de tentar novamente.'},
  'es-MX': {openActions: 'Abrir GitHub Actions (nueva pestaña)', queued: 'En cola', inProgress: 'En curso', success: 'Completado con éxito', failed: 'Terminó sin éxito. Consulta GitHub Actions.', unavailable: 'Estado en vivo no disponible. Consulta GitHub Actions antes de reintentar.'},
};

const channelFields = {
  none: [],
  telegram: ['telegram-token', 'telegram-chat-id'],
  email: ['gmail-email', 'gmail-app-password'],
};
const secretFields = [...Object.values(channelFields).flat(), 'secrets-github-token', 'scan-github-token'];

const copy = {
  'en-US': {
    publishGroup: 'Set up your private GitHub repository (optional)',
    combinedTokenHelp: 'Use three short-lived fine-grained tokens, each limited to this private repository and the permissions listed for its step. Alternatively, use one token for this repository with Contents, Secrets, and Actions: Read and write, plus Metadata: Read. If using the same token, enter it again manually for every action that needs it, including after verification. The page clears token fields after submission and does not carry tokens between actions.',
    publishTitle: 'Publish to a private GitHub repository (optional)',
    tokenHelp: 'To publish the reviewed files, select only your private copy under Repository access. Under Repository permissions, set Contents: Read and write and keep Metadata: Read. No Secrets or Actions permission is needed for this step. Use a short-lived token and enter it again after verification.',
    tokenVerifyHelp: 'If you only want to verify the private repository, Metadata: Read is enough.',
    githubRepo: 'Private repository (owner/name)', githubToken: 'Fine-grained GitHub token',
    verify: 'Verify private repository', publish: 'Publish reviewed files',
    privacyHelp: 'Redaction removes common identifiers but does not anonymize the files. If you publish, only your reviewed user_profile.json and sanitized_resume.md go directly to the confirmed private repository and remain in its Git history. The token is used in memory only. Do not make the repository public.',
    consent: 'I understand how my data will be handled and consent to publishing these files to the verified private destination.',
    verified: 'Verified private destination and default branch:', missingToken: 'Enter your fine-grained token.',
    invalidRepo: 'Enter your private GitHub repository URL or owner/repo. The public template is not allowed.',
    privateRequired: 'GitHub did not confirm the requested private repository and default branch. Publication is blocked.',
    targetChanged: 'The destination or branch changed. Verify the repository again before publishing.',
    verifying: 'Verifying the repository with GitHub…', publishing: 'Publishing the two reviewed files…',
    published: 'Both reviewed files were published in one commit.',
    githubRequest: 'GitHub did not confirm the operation. Check your token and repository settings. If you pressed Publish, check the destination before trying again.',
    telegramChatId: 'Telegram chat ID', telegramToken: 'Telegram bot token',
    gmailEmail: 'Gmail address', gmailPassword: 'Gmail app password',
    missingSecrets: 'Enter both credentials for the selected notification channel.',
    scanTitle: '6. Run your first scan (optional)',
    scanHelp: 'This starts a real job scan, which may send matching jobs to your configured channel. It does not change the schedule. Check the Actions tab for progress.',
    scanTokenHelp: 'Use a short-lived fine-grained GitHub token limited to this repository, with Actions: Read and write, Contents: Read, and Metadata: Read. The field clears after submission.',
    runScan: 'Run first scan', dispatching: 'Requesting the first scan from GitHub…',
    scanQueued: 'GitHub accepted the first scan request. Check the Actions tab to see whether it finishes successfully.',
    scanFailed: 'GitHub did not confirm the scan request. Check the Actions tab before trying again to avoid duplicate runs.',
    setupTargetChanged: 'The private destination, default branch or published revision could not be confirmed. Verify the repository and publish the reviewed files again.',
  },
  'pt-BR': {
    publishGroup: 'Configure seu repositório privado do GitHub (opcional)',
    combinedTokenHelp: 'Use três tokens granulares de curta duração, cada um limitado a este repositório privado e às permissões da sua etapa. Como alternativa, use um só token para este repositório com Contents, Secrets e Actions: Read and write, além de Metadata: Read. Se usar o mesmo token, digite-o novamente em cada ação que o exigir, inclusive após verificar o repositório. A página limpa os campos de token após o envio e não transfere o token entre ações.',
    publishTitle: 'Publique em um repositório privado do GitHub (opcional)',
    tokenHelp: 'Para publicar os arquivos revisados, selecione apenas sua cópia privada em Repository access. Em Repository permissions, configure Contents: Read and write e mantenha Metadata: Read. Não é preciso dar acesso a Secrets ou Actions nesta etapa. Use um token de curta duração e informe-o novamente após a verificação.',
    tokenVerifyHelp: 'Se quiser apenas verificar o repositório privado, Metadata: Read é suficiente.',
    githubRepo: 'Repositório privado (proprietário/nome)', githubToken: 'Token granular do GitHub',
    verify: 'Verificar repositório privado', publish: 'Publicar arquivos revisados',
    privacyHelp: 'A remoção de identificadores comuns não anonimiza os arquivos. Se você publicar, apenas os arquivos revisados user_profile.json e sanitized_resume.md vão diretamente ao repositório privado confirmado e ficam no histórico do Git. O token é usado apenas em memória. Não torne o repositório público.',
    consent: 'Entendo como meus dados serão tratados e autorizo a publicação destes arquivos no destino privado verificado.',
    verified: 'Destino privado e branch padrão verificados:', missingToken: 'Informe seu token granular.',
    invalidRepo: 'Informe a URL do repositório privado do GitHub ou proprietário/nome. O template público não é permitido.',
    privateRequired: 'O GitHub não confirmou o repositório privado solicitado e a branch padrão. A publicação foi bloqueada.',
    targetChanged: 'O destino ou a branch mudou. Verifique o repositório novamente antes de publicar.',
    verifying: 'Verificando o repositório no GitHub…', publishing: 'Publicando os dois arquivos revisados…',
    published: 'Os dois arquivos revisados foram publicados em um único commit.',
    githubRequest: 'O GitHub não confirmou a operação. Confira o token e as configurações. Se clicou em Publicar, confira o destino antes de tentar novamente.',
    telegramChatId: 'ID do chat do Telegram', telegramToken: 'Token do bot do Telegram',
    gmailEmail: 'Endereço do Gmail', gmailPassword: 'Senha de app do Gmail',
    missingSecrets: 'Informe as duas credenciais do canal de notificação selecionado.',
    scanTitle: '6. Execute sua primeira busca (opcional)',
    scanHelp: 'Esta ação inicia uma busca real de vagas e pode enviar vagas compatíveis ao canal configurado. O agendamento não muda. Acompanhe o progresso na aba Actions.',
    scanTokenHelp: 'Use um token granular do GitHub de curta duração, limitado a este repositório, com Actions: Read and write, Contents: Read e Metadata: Read. O campo é limpo ao enviar.',
    runScan: 'Executar primeira busca', dispatching: 'Solicitando a primeira busca no GitHub…',
    scanQueued: 'O GitHub aceitou a solicitação da primeira busca. Confira na aba Actions se a execução foi concluída com sucesso.',
    scanFailed: 'O GitHub não confirmou a solicitação de busca. Confira a aba Actions antes de tentar novamente para evitar execuções duplicadas.',
    setupTargetChanged: 'Não foi possível confirmar o destino privado, a branch padrão ou a revisão publicada. Verifique o repositório e publique os arquivos revisados novamente.',
  },
  'es-MX': {
    publishGroup: 'Configura tu repositorio privado de GitHub (opcional)',
    combinedTokenHelp: 'Usa tres tokens granulares de corta duración, cada uno limitado a este repositorio privado y a los permisos indicados en su paso. También puedes usar un solo token para este repositorio con Contents, Secrets y Actions: Read and write, además de Metadata: Read. Si usas el mismo token, vuelve a ingresarlo manualmente en cada acción que lo requiera, incluida la publicación después de verificar el repositorio. La página limpia los campos de token al enviar y no transfiere el token entre acciones.',
    publishTitle: 'Publica en un repositorio privado de GitHub (opcional)',
    tokenHelp: 'Para publicar los archivos revisados, selecciona solo tu copia privada en Repository access. En Repository permissions, configura Contents: Read and write y conserva Metadata: Read. Este paso no requiere acceso a Secrets ni Actions. Usa un token de corta duración y vuelve a ingresarlo tras la verificación.',
    tokenVerifyHelp: 'Si solo quieres verificar el repositorio privado, Metadata: Read es suficiente.',
    githubRepo: 'Repositorio privado (propietario/nombre)', githubToken: 'Token granular de GitHub',
    verify: 'Verificar repositorio privado', publish: 'Publicar archivos revisados',
    privacyHelp: 'Eliminar identificadores comunes no anonimiza los archivos. Si publicas, solo tus archivos revisados user_profile.json y sanitized_resume.md van directamente al repositorio privado confirmado y quedan en el historial de Git. El token solo se usa en memoria. No hagas público el repositorio.',
    consent: 'Entiendo cómo se tratarán mis datos y autorizo la publicación de estos archivos en el destino privado verificado.',
    verified: 'Destino privado y rama predeterminada verificados:', missingToken: 'Ingresa tu token granular.',
    invalidRepo: 'Ingresa la URL del repositorio privado de GitHub o propietario/nombre. No se permite la plantilla pública.',
    privateRequired: 'GitHub no confirmó el repositorio privado solicitado y la rama predeterminada. Se bloqueó la publicación.',
    targetChanged: 'El destino o la rama cambió. Verifica el repositorio de nuevo antes de publicar.',
    verifying: 'Verificando el repositorio en GitHub…', publishing: 'Publicando los dos archivos revisados…',
    published: 'Los dos archivos revisados se publicaron en un solo commit.',
    githubRequest: 'GitHub no confirmó la operación. Revisa el token y la configuración. Si hiciste clic en Publicar, revisa el destino antes de intentarlo de nuevo.',
    telegramChatId: 'ID del chat de Telegram', telegramToken: 'Token del bot de Telegram',
    gmailEmail: 'Dirección de Gmail', gmailPassword: 'Contraseña de aplicación de Gmail',
    missingSecrets: 'Ingresa las dos credenciales del canal de notificación seleccionado.',
    scanTitle: '6. Ejecuta tu primera búsqueda (opcional)',
    scanHelp: 'Esta acción inicia una búsqueda real de empleos y puede enviar coincidencias al canal configurado. No cambia la programación. Consulta el progreso en la pestaña Actions.',
    scanTokenHelp: 'Usa un token granular de GitHub de corta duración, limitado a este repositorio, con Actions: Read and write, Contents: Read y Metadata: Read. El campo se limpia al enviar.',
    runScan: 'Ejecutar primera búsqueda', dispatching: 'Solicitando la primera búsqueda a GitHub…',
    scanQueued: 'GitHub aceptó la solicitud de la primera búsqueda. Consulta la pestaña Actions para saber si termina correctamente.',
    scanFailed: 'GitHub no confirmó la solicitud de búsqueda. Revisa la pestaña Actions antes de volver a intentarlo para evitar ejecuciones duplicadas.',
    setupTargetChanged: 'No se pudo confirmar el destino privado, la rama predeterminada o la revisión publicada. Verifica el repositorio y vuelve a publicar los archivos revisados.',
  },
};

const reviewCopy = {
  'en-US': {reviewRequired: 'Before publishing, confirm your review in Step 3.', goToReview: 'Go to Step 3'},
  'pt-BR': {reviewRequired: 'Antes de publicar, confirme sua revisão no passo 3.', goToReview: 'Ir para o passo 3'},
  'es-MX': {reviewRequired: 'Antes de publicar, confirma tu revisión en el paso 3.', goToReview: 'Ir al paso 3'},
};

const scheduleCopy = {
  'en-US': {repoInput: 'Private GitHub repository URL or owner/repo', syncCron: 'Also update the job scan schedule on GitHub Actions',
    cronHelp: 'Updates only the scan schedule in .github/workflows/job_monitor.yml. For this optional change only, add Workflows: Read and write to the publication token. If GitHub refuses the change, no profile files are published. Leave unchecked to publish only the reviewed files.',
    cronPublished: 'Both reviewed files and the scan schedule were published in one commit.',
    scheduleUnavailable: 'The existing workflow schedule could not be safely updated. No profile files were published.'},
  'pt-BR': {repoInput: 'URL do repositório privado do GitHub ou proprietário/nome', syncCron: 'Também atualizar o agendamento da busca no GitHub Actions',
    cronHelp: 'Atualiza apenas o agendamento em .github/workflows/job_monitor.yml. Somente para essa alteração opcional, adicione Workflows: Read and write ao token de publicação. Se o GitHub recusar a alteração, os arquivos do perfil não serão publicados. Deixe desmarcado para publicar apenas os arquivos revisados.',
    cronPublished: 'Os dois arquivos revisados e o agendamento da busca foram publicados em um único commit.',
    scheduleUnavailable: 'Não foi possível atualizar o agendamento existente com segurança. Os arquivos do perfil não foram publicados.'},
  'es-MX': {repoInput: 'URL del repositorio privado de GitHub o propietario/nombre', syncCron: 'Actualizar también la programación de búsqueda en GitHub Actions',
    cronHelp: 'Solo actualiza la programación en .github/workflows/job_monitor.yml. Solo para este cambio opcional, agrega Workflows: Read and write al token de publicación. Si GitHub rechaza el cambio, no se publicarán los archivos del perfil. Deja la casilla sin marcar para publicar solo los archivos revisados.',
    cronPublished: 'Los dos archivos revisados y la programación de búsqueda se publicaron en un solo commit.',
    scheduleUnavailable: 'No se pudo actualizar de forma segura la programación existente. No se publicaron los archivos del perfil.'},
};

const sessionCopy = {
  'en-US': {
    combinedTokenHelp: 'Use a short-lived token scoped to this private repository. The wizard reuses it only in this tab until you clear it or close the tab. To use different permissions for a later step, enter a replacement token there.',
    tokenHelp: 'Publication needs Contents: Read and write and Metadata: Read. No Secrets or Actions permission is needed for this step. After verification, the same token is available in this tab until cleared.',
    githubSessionActive: 'Using active session GitHub token (this tab only)',
    notifySessionActive: 'Notification credentials are saved for this tab until you clear them or close the tab.',
    clearNotifyCredentials: 'Clear notification credentials',
    privateCopyHelp: 'Select Private, never Public, when creating your copy. The wizard automatically blocks public repositories.',
    telegramCredentialHelp: 'Send /newbot to @BotFather and copy your bot token. Open a private chat with your new bot and send /start or another message. From a trusted local client, call getUpdates on the official Telegram Bot API (api.telegram.org) and copy the numeric message.chat.id from your message. Never give the bot token to a third-party bot or site to find your chat ID.',
    gmailCredentialHelp: 'Enable 2-Step Verification in your Google Account, then create a 16-character App Password. Use that password here, not your usual Google Account password.',
    createPrivateCopy: 'Create a copy on GitHub (new tab)', changeToken: 'Change token',
    clearSessionTokens: 'Clear session tokens',
    saveGeminiKey: 'Also save my session Gemini API key as GEMINI_API_KEY for weekly AI audits',
    setupGeminiKey: 'Gemini API key for weekly audits', missingGeminiKey: 'Enter a Gemini API key or uncheck the optional setting.',
    geminiSecretHelp: 'Optional. This encrypts and saves the key in this private repository, replacing any existing GEMINI_API_KEY. Clearing this tab does not delete saved secrets. Remove the secret in GitHub or revoke the key in Google to stop using it.',
  },
  'pt-BR': {
    combinedTokenHelp: 'Use um token de curta duração limitado a este repositório privado. O assistente o reutiliza apenas nesta aba até você limpar ou fechar a aba. Se precisar de outras permissões numa etapa posterior, informe outro token nessa etapa.',
    tokenHelp: 'A publicação exige Contents: Read and write e Metadata: Read. Esta etapa não precisa de Secrets ou Actions. Após a verificação, o mesmo token fica disponível nesta aba até ser limpo.',
    githubSessionActive: 'Usando o token ativo do GitHub (apenas nesta aba)',
    notifySessionActive: 'As credenciais de notificação estão salvas nesta aba até você limpá-las ou fechar a aba.',
    clearNotifyCredentials: 'Limpar credenciais de notificação',
    privateCopyHelp: 'Selecione Private (privado), nunca Public (público), ao criar sua cópia. O assistente bloqueia repositórios públicos automaticamente.',
    telegramCredentialHelp: 'Envie /newbot para @BotFather e copie o token do bot. Abra uma conversa privada com o novo bot e envie /start ou outra mensagem. Em um cliente local de confiança, chame getUpdates na API oficial de bots do Telegram (api.telegram.org) e copie o message.chat.id numérico da sua mensagem. Nunca informe o token a bots ou sites de terceiros para descobrir o ID do chat.',
    gmailCredentialHelp: 'Ative a verificação em duas etapas na sua Conta do Google e crie uma senha de app de 16 caracteres. Use essa senha aqui, não a senha normal da sua conta.',
    createPrivateCopy: 'Criar uma cópia no GitHub (nova aba)', changeToken: 'Alterar token',
    clearSessionTokens: 'Limpar tokens da sessão',
    saveGeminiKey: 'Também salvar minha chave do Gemini da sessão como GEMINI_API_KEY para auditorias semanais com IA',
    setupGeminiKey: 'Chave da API do Gemini para auditorias semanais', missingGeminiKey: 'Informe a chave da API do Gemini ou desmarque a opção.',
    geminiSecretHelp: 'Opcional. A chave é criptografada e salva neste repositório privado, substituindo qualquer GEMINI_API_KEY existente. Limpar a aba não apaga os secrets salvos. Remova o secret no GitHub ou revogue a chave no Google para deixar de usá-la.',
  },
  'es-MX': {
    combinedTokenHelp: 'Usa un token de corta duración limitado a este repositorio privado. El asistente solo lo reutiliza en esta pestaña hasta que lo borres o cierres la pestaña. Si necesitas otros permisos en un paso posterior, ingresa otro token en ese paso.',
    tokenHelp: 'La publicación requiere Contents: Read and write y Metadata: Read. Este paso no necesita permisos de Secrets ni Actions. Tras la verificación, el mismo token queda disponible en esta pestaña hasta que lo borres.',
    githubSessionActive: 'Se usa el token activo de GitHub (solo en esta pestaña)',
    notifySessionActive: 'Las credenciales de notificación están guardadas en esta pestaña hasta que las borres o cierres la pestaña.',
    clearNotifyCredentials: 'Borrar credenciales de notificación',
    privateCopyHelp: 'Selecciona Private (privado), nunca Public (público), al crear tu copia. El asistente bloquea automáticamente los repositorios públicos.',
    telegramCredentialHelp: 'Envía /newbot a @BotFather y copia el token del bot. Abre un chat privado con el bot nuevo y envía /start u otro mensaje. Desde un cliente local de confianza, llama a getUpdates en la API oficial de bots de Telegram (api.telegram.org) y copia el message.chat.id numérico de tu mensaje. Nunca compartas el token con bots ni sitios de terceros para averiguar el ID del chat.',
    gmailCredentialHelp: 'Activa la verificación en dos pasos en tu Cuenta de Google y crea una contraseña de aplicación de 16 caracteres. Usa esa contraseña aquí, no la contraseña habitual de tu cuenta.',
    createPrivateCopy: 'Crear una copia en GitHub (nueva pestaña)', changeToken: 'Cambiar token',
    clearSessionTokens: 'Borrar los tokens de la sesión',
    saveGeminiKey: 'Guardar también mi clave de Gemini de la sesión como GEMINI_API_KEY para auditorías semanales con IA',
    setupGeminiKey: 'Clave de la API de Gemini para auditorías semanales', missingGeminiKey: 'Ingresa una clave de la API de Gemini o desmarca la opción.',
    geminiSecretHelp: 'Opcional. La clave se cifra y se guarda en este repositorio privado, reemplazando cualquier GEMINI_API_KEY existente. Borrar los tokens de esta pestaña no elimina los secretos guardados. Elimina el secreto en GitHub o revoca la clave en Google para dejar de usarla.',
  },
};

const tokenChecklistCopy = {
  'en-US': {
    tokenChecklistTitle: 'Token checklist for Steps 3 to 5',
    openTokenPage: 'Open GitHub fine-grained token page (new tab)',
    tokenNameLabel: 'Token name:', tokenExpirationLabel: 'Expiration:',
    tokenAccessLabel: 'Repository access:', tokenPermissionsLabel: 'Repository permissions:',
    copyTokenValue: 'Copy', copyTokenName: 'Copy suggested token name', copyTokenRepo: 'Copy private repository name',
    tokenExpiration: 'Choose 7 days or a shorter period.',
    tokenRepoAccess: 'Choose Only select repositories and select only your private copy:',
    tokenWorkflowOptional: '(only if you opt in to update the schedule)',
    tokenMetadata: 'GitHub selects Metadata: Read automatically.',
    tokenAfterSetup: 'Once setup is complete, GitHub Actions keeps running even after this token expires or is revoked. Scheduled runs use GitHub’s own GITHUB_TOKEN and the repository secrets you saved.',
    tokenNameCopied: 'Suggested token name copied.', tokenRepoCopied: 'Private repository name copied.',
    tokenCopyFailed: 'Could not copy. Select the value and copy it manually.',
  },
  'pt-BR': {
    tokenChecklistTitle: 'Checklist do token para as etapas 3 a 5',
    openTokenPage: 'Abrir página de criação do token no GitHub (nova aba)',
    tokenNameLabel: 'Nome do token (Token name):', tokenExpirationLabel: 'Validade (Expiration):',
    tokenAccessLabel: 'Acesso a repositórios (Repository access):', tokenPermissionsLabel: 'Permissões (Repository permissions):',
    copyTokenValue: 'Copiar', copyTokenName: 'Copiar nome sugerido do token', copyTokenRepo: 'Copiar nome do repositório privado',
    tokenExpiration: 'Escolha 7 dias (7 days) ou um prazo menor.',
    tokenRepoAccess: 'Escolha Only select repositories e selecione apenas sua cópia privada:',
    tokenWorkflowOptional: '(somente se você optar por atualizar o agendamento)',
    tokenMetadata: 'O GitHub marca Metadata: Read automaticamente.',
    tokenAfterSetup: 'Após a configuração, o GitHub Actions continua rodando mesmo que esse token expire ou seja revogado. As execuções agendadas usam o GITHUB_TOKEN do próprio GitHub e os secrets que você salvou no repositório.',
    tokenNameCopied: 'Nome sugerido do token copiado.', tokenRepoCopied: 'Nome do repositório privado copiado.',
    tokenCopyFailed: 'Não foi possível copiar. Selecione o valor e copie manualmente.',
  },
  'es-MX': {
    tokenChecklistTitle: 'Lista de verificación del token para los pasos 3 a 5',
    openTokenPage: 'Abrir página de creación del token en GitHub (nueva pestaña)',
    tokenNameLabel: 'Nombre del token (Token name):', tokenExpirationLabel: 'Vencimiento (Expiration):',
    tokenAccessLabel: 'Acceso a repositorios (Repository access):', tokenPermissionsLabel: 'Permisos (Repository permissions):',
    copyTokenValue: 'Copiar', copyTokenName: 'Copiar nombre sugerido del token', copyTokenRepo: 'Copiar nombre del repositorio privado',
    tokenExpiration: 'Elige 7 días (7 days) o un plazo más corto.',
    tokenRepoAccess: 'Elige Only select repositories y selecciona solo tu copia privada:',
    tokenWorkflowOptional: '(solo si eliges actualizar la programación)',
    tokenMetadata: 'GitHub selecciona Metadata: Read automáticamente.',
    tokenAfterSetup: 'Una vez terminada la configuración, GitHub Actions sigue funcionando aunque este token caduque o se revoque. Las ejecuciones programadas usan el GITHUB_TOKEN de GitHub y los secretos que guardaste en el repositorio.',
    tokenNameCopied: 'Se copió el nombre sugerido del token.', tokenRepoCopied: 'Se copió el nombre del repositorio privado.',
    tokenCopyFailed: 'No se pudo copiar. Selecciona el valor y cópialo manualmente.',
  },
};

const alertCopy = {
  'en-US': {
    channelHelp: 'Choose your notification channel. After publishing, save changes here before running a scan. Selecting a channel alone does not change GitHub.',
    secretsTitle: 'Save notification settings (optional)', saveSecrets: 'Save notification settings',
    secretsHelp: 'If the channel changed, saving updates only the notification channel in your published profile. Credentials are encrypted in your browser and saved as GitHub Actions secrets in this private repository. Existing secrets may be replaced. Choosing None does not delete secrets. The fields clear on submission. No test message is sent.',
    secretsTokenHelp: 'Use a short-lived token scoped to this private repository with Metadata: Read and Contents: Read. Grant Contents: Read and write to change the channel, and Secrets: Read and write to save credentials.',
    secretsConsent: 'I consent to updating the changed notification channel and saving any selected encrypted credentials in this private repository.',
    savingSecrets: 'Saving notification settings to GitHub…',
    secretsSaved: 'Notification settings saved. No scan has been started.',
    secretsFailed: 'GitHub did not confirm the full save. Some secrets or the profile may have changed. Check GitHub before trying again. The first scan is blocked for unsaved settings.',
  },
  'pt-BR': {
    channelHelp: 'Escolha o canal de notificação. Após publicar, salve as alterações aqui antes de executar a busca. Selecionar um canal não altera nada no GitHub.',
    secretsTitle: 'Salve as configurações de notificação (opcional)', saveSecrets: 'Salvar configurações de notificação',
    secretsHelp: 'Se o canal mudou, salvar altera apenas o canal de notificação no perfil publicado. As credenciais são criptografadas no navegador e salvas como segredos do GitHub Actions neste repositório privado. Segredos existentes podem ser substituídos. Escolher Nenhum não apaga segredos. Os campos são limpos ao enviar. Nenhuma mensagem de teste é enviada.',
    secretsTokenHelp: 'Use um token de curta duração limitado a este repositório privado com Metadata: Read e Contents: Read. Conceda Contents: Read and write para mudar o canal e Secrets: Read and write para salvar credenciais.',
    secretsConsent: 'Autorizo atualizar o canal de notificação, se alterado, e salvar as credenciais selecionadas e criptografadas neste repositório privado.',
    savingSecrets: 'Salvando configurações de notificação no GitHub…',
    secretsSaved: 'Configurações de notificação salvas. Nenhuma busca foi iniciada.',
    secretsFailed: 'O GitHub não confirmou a operação completa. Alguns segredos ou o perfil podem ter mudado. Confira no GitHub antes de tentar novamente. A primeira busca está bloqueada para configurações não salvas.',
  },
  'es-MX': {
    channelHelp: 'Elige el canal de notificación. Después de publicar, guarda los cambios aquí antes de iniciar una búsqueda. Seleccionar un canal no modifica nada en GitHub.',
    secretsTitle: 'Guarda la configuración de notificaciones (opcional)', saveSecrets: 'Guardar configuración de notificaciones',
    secretsHelp: 'Si cambiaste el canal, guardar solo actualiza el canal de notificación en el perfil publicado. Las credenciales se cifran en el navegador y se guardan como secretos de GitHub Actions en este repositorio privado. Los secretos existentes se pueden reemplazar. Elegir Ninguno no elimina secretos. Los campos se limpian al enviar. No se envía un mensaje de prueba.',
    secretsTokenHelp: 'Usa un token de corta duración limitado a este repositorio privado con Metadata: Read y Contents: Read. Otorga Contents: Read and write para cambiar el canal y Secrets: Read and write para guardar credenciales.',
    secretsConsent: 'Autorizo actualizar el canal de notificación, si cambió, y guardar las credenciales seleccionadas y cifradas en este repositorio privado.',
    savingSecrets: 'Guardando la configuración de notificaciones en GitHub…',
    secretsSaved: 'Se guardó la configuración de notificaciones. No se ha iniciado ninguna búsqueda.',
    secretsFailed: 'GitHub no confirmó la operación completa. Es posible que algunos secretos o el perfil hayan cambiado. Revisa GitHub antes de volver a intentarlo. La primera búsqueda está bloqueada para la configuración sin guardar.',
  },
};

export function setupPublication({get, reviewed, files, geminiSession}) {
  const notifyKeyMap = {
    'telegram-token': 'telegramToken',
    'telegram-chat-id': 'telegramChatId',
    'gmail-email': 'gmailUser',
    'gmail-app-password': 'gmailPassword',
  };
  let githubToken = getSessionKey('github');
  let actionController;
  let editingToken = null;
  const tokenSteps = ['secrets', 'scan'];
  for (const step of tokenSteps) {
    get(`change-${step}-token`).addEventListener('click', () => {
      if (busy) return;
      if (editingToken === step) {
        get(`${step}-github-token`).value = '';
        editingToken = null;
        render();
      } else {
        editingToken = step;
        render();
        get(`${step}-github-token`).focus();
      }
    });
  }
  const githubFields = ['github-token', 'secrets-github-token', 'scan-github-token'].map(get);
  function setGithubToken(value) {
    githubToken = typeof value === 'string' ? value.trim() : '';
    if (githubToken) setSessionKey('github', githubToken);
    else clearSessionKey('github');
  }
  function readCredential(field) {
    if (field.value) setGithubToken(field.value);
    else if (!githubToken) githubToken = getSessionKey('github');
    for (const input of githubFields) input.value = '';
    editingToken = null;
    return githubToken;
  }
  const saveGemini = get('save-gemini-key');
  const setupGeminiKey = get('setup-gemini-key');
  for (const input of githubFields) input.addEventListener('input', () => {
    setGithubToken(input.value);
    for (const other of githubFields) if (other !== input) other.value = '';
    render();
  });
  for (const [id, storageKey] of Object.entries(notifyKeyMap)) {
    get(id)?.addEventListener('input', () => {
      const val = get(id).value.trim();
      if (val) setSessionKey(storageKey, val);
      render();
    });
  }
  get('clear-notify-credentials')?.addEventListener('click', () => {
    for (const [id, storageKey] of Object.entries(notifyKeyMap)) {
      clearSessionKey(storageKey);
      if (get(id)) get(id).value = '';
    }
    render();
  });
  saveGemini.addEventListener('change', () => { setupGeminiKey.value = ''; render(); });
  const controls = get('publish-controls');
  const field = get('github-token');
  const repo = get('github-repo');
  const verified = get('verified-destination');
  const consent = get('publish-consent');
  const status = get('publication-status');
  const secretsSection = get('notification-secrets');
  const secretsConsent = get('secrets-consent');
  const channelSelect = get('channel');
  const scanSection = get('first-scan');
  let destination = null;
  let published = null;
  let secretsSaved = false;
  let scanRequested = false;
  let scanState = '';
  let scanController;
  let actionsTarget;
  let busy = false;
  let revision = 0;
  let message = '';

  const syncCron = get('sync-cron');
  function parsedRepository() {
    try { return repositoryName(repo.value); } catch { return ''; }
  }

  const copyName = get('copy-token-name');
  const copyRepo = get('copy-token-repo');
  const copyStatus = get('token-copy-status');
  let copyAttempt = 0;
  let copyMessage = '';

  function renderCopyStatus() {
    const text = tokenChecklistCopy[get('locale').value];
    const announcement = copyMessage ? text[copyMessage] : '';
    renderStatusBanner(copyStatus, announcement, copyMessage === 'tokenCopyFailed' ? 'error' : 'success');
  }

  async function copyChecklistValue(value, success) {
    if (!value) return;
    const attempt = ++copyAttempt;
    copyMessage = '';
    renderCopyStatus();
    try {
      await navigator.clipboard.writeText(value);
      if (attempt === copyAttempt) copyMessage = success;
    } catch {
      if (attempt === copyAttempt) copyMessage = 'tokenCopyFailed';
    }
    renderCopyStatus();
  }

  // Copy only non-secret checklist values, never credentials or destination input as-is.
  copyName.addEventListener('click', () => copyChecklistValue(get('setup-token-name').textContent, 'tokenNameCopied'));
  copyRepo.addEventListener('click', () => copyChecklistValue(parsedRepository().split('/')[1], 'tokenRepoCopied'));
  repo.addEventListener('input', () => {
    copyAttempt++;
    copyMessage = '';
    renderCopyStatus();
  });

  function canProvision() {
    return published && reviewed() && published.target.name === parsedRepository();
  }

  function selectedChannel() {
    const channel = channelSelect.value;
    return Object.hasOwn(channelFields, channel) ? channel : null;
  }

  function scanAvailable() {
    return Boolean(canProvision() && selectedChannel() === published.channel &&
      (secretsSaved || published.channel === 'none'));
  }

  function render() {
    const locale = get('locale').value;
    const text = {...copy[locale], ...scheduleCopy[locale], ...reviewCopy[locale], ...tokenChecklistCopy[locale], ...sessionCopy[locale], ...alertCopy[locale]};
    const name = parsedRepository();
    const repoName = get('token-repo-name');
    const repositoryDisplay = name ? name.split('/')[1] : '<your-private-repo>';
    if (repoName.textContent !== repositoryDisplay) repoName.textContent = repositoryDisplay;
    copyRepo.disabled = !name;
    copyName.setAttribute('aria-label', text.copyTokenName);
    copyRepo.setAttribute('aria-label', text.copyTokenRepo);
    renderCopyStatus();
    renderStatusBanner(get('parsed-repository'), name);
    repo.setAttribute('aria-invalid', String(Boolean(repo.value.trim()) && !name));
    syncCron.disabled = busy || !destination;
    document.querySelectorAll('[data-t]').forEach(node => {
      if (Object.hasOwn(text, node.dataset.t)) node.textContent = text[node.dataset.t];
    });
    const scanText = scanCopy[locale];
    const progress = scanState ? scanText[scanState] : '';
    const scanTone = {queued: 'progress', inProgress: 'progress', success: 'success', failed: 'error', unavailable: 'warning'};
    renderStatusBanner(get('scan-progress'), progress, scanTone[scanState]);
    const actions = get('open-actions');
    actions.textContent = scanText.openActions;
    actions.hidden = !actionsTarget;
    if (actionsTarget) actions.href = `https://github.com/${actionsTarget}/actions`;
    else actions.removeAttribute('href');
    const target = published?.target ?? destination;
    const channel = selectedChannel();
    const channelChanged = Boolean(published && channel !== published.channel);
    const showSecrets = Boolean(canProvision() && channel && (!secretsSaved || channelChanged));
    const showScan = scanAvailable();
    get('scan-prerequisite').hidden = showScan;
    for (const area of [controls, secretsSection, scanSection]) area.setAttribute('aria-busy', String(busy));
    renderStatusBanner(verified, target ? `${text.verified} ${target.name} (${target.branch})` : '', 'success');
    const reviewComplete = reviewed();
    const publishButton = get('publish');
    get('review-required').hidden = reviewComplete;
    if (reviewComplete) publishButton.removeAttribute('aria-describedby');
    else publishButton.setAttribute('aria-describedby', 'review-required');
    publishButton.disabled = !(destination && !busy && reviewComplete && consent.checked);
    get('verify-repo').disabled = busy;
    consent.disabled = busy || !destination;
    repo.disabled = field.disabled = channelSelect.disabled = busy;
    secretsSection.hidden = !showSecrets;
    scanSection.hidden = !showScan;
    get('telegram-secrets').hidden = !showSecrets || channel !== 'telegram';
    get('gmail-secrets').hidden = !showSecrets || channel !== 'email';
    for (const id of secretFields) {
      get(id).disabled = busy || !(id === 'scan-github-token' ? showScan : showSecrets &&
        (id === 'secrets-github-token' || channelFields[channel].includes(id)));
    }
    secretsConsent.disabled = busy || !showSecrets;
    get('save-secrets').disabled = busy || !showSecrets || !secretsConsent.checked ||
      (channel === 'none' && !channelChanged && !saveGemini.checked);
    get('run-first-scan').disabled = busy || !showScan || scanRequested;
    renderCredentialStatus(text, showSecrets);
    const announcement = message ? text[message] : '';
    const tone = ['verifying', 'publishing', 'savingSecrets', 'dispatching', 'scanQueued'].includes(message) ? 'progress' :
      ['published', 'cronPublished', 'secretsSaved'].includes(message) ? 'success' : 'error';
    renderStatusBanner(status, announcement, tone);
  }

  function clearSecretInputs() {
    for (const id of secretFields) get(id).value = '';
    secretsConsent.checked = false;
    saveGemini.checked = false;
    setupGeminiKey.value = '';
  }

  function renderCredentialStatus(text, showSecrets) {
    const hasGemini = Boolean(geminiSession.get());
    const hasNotify = Object.values(notifyKeyMap).some(key => Boolean(getSessionKey(key)));
    const sessionStatus = get('session-token-status');
    const announcement = githubToken ? text.githubSessionActive : '';
    for (const step of tokenSteps) {
      const editing = editingToken === step;
      get(`${step}-token-entry`).hidden = Boolean(githubToken) && !editing;
      get(`${step}-token-session`).hidden = !githubToken && !editing;
      const button = get(`change-${step}-token`);
      button.setAttribute('aria-expanded', String(editing));
      button.disabled = busy;
    }
    renderStatusBanner(sessionStatus, announcement);
    get('clear-session-tokens').textContent = text.clearSessionTokens;
    // Once shown, keep this card in the layout. Collapsing it while focus moves
    // can shift a pointer target between pointerdown and pointerup.
    if (announcement) get('session-credentials').hidden = false;
    const notifyBar = get('notify-session');
    if (notifyBar) {
      notifyBar.hidden = !showSecrets || !hasNotify;
      renderStatusBanner(get('notify-session-status'), hasNotify ? text.notifySessionActive : '', 'info');
    }
    saveGemini.disabled = busy || !showSecrets;
    get('setup-gemini-field').hidden = !showSecrets || !saveGemini.checked || hasGemini;
    if (get('setup-gemini-field').hidden) setupGeminiKey.value = '';
    setupGeminiKey.disabled = busy || get('setup-gemini-field').hidden;
  }

  function clearSession() {
    setGithubToken('');
    clearSessionKey('githubRepo');
    editingToken = null;
    actionController?.abort();
    destination = null;
    reset();
  }

  function reset() {
    revision++;
    actionController?.abort();
    published = null;
    secretsSaved = scanRequested = false;
    scanController?.abort();
    scanController = undefined;
    scanState = '';
    actionsTarget = undefined;
    consent.checked = false;
    syncCron.checked = false;
    field.value = '';
    clearSecretInputs();
    message = '';
    render();
  }
  // Never reuse a token implicitly after the repository input changes.
  repo.addEventListener('input', clearSession);
  consent.addEventListener('change', render);
  secretsConsent.addEventListener('change', render);

  function failure(error) {
    const code = error?.message;
    message = ['invalidRepo', 'privateRequired', 'targetChanged', 'missingToken', 'scheduleUnavailable'].includes(code) ? code : 'githubRequest';
  }

  function setupFailure(error, fallback) {
    if (['targetChanged', 'privateRequired', 'invalidRepo'].includes(error?.message)) {
      reset();
      message = 'setupTargetChanged';
    } else {
      message = fallback;
    }
  }

  async function run(pendingMessage, work, onSuccess, onFailure, focus = status) {
    const action = revision;
    const controller = new AbortController();
    actionController = controller;
    busy = true;
    message = pendingMessage;
    render();
    try {
      const result = await work(controller.signal);
      if (action === revision) onSuccess(result);
    } catch (error) {
      if (action === revision) onFailure(error);
    } finally {
      actionController = undefined;
      busy = false;
      render();
      if (action === revision || message === 'setupTargetChanged') focus.focus();
    }
  }

  get('verify-repo').addEventListener('click', () => {
    if (busy) return;
    const credential = readCredential(field);
    destination = null;
    reset();
    return run('verifying', signal => {
      const name = repositoryName(repo.value);
      if (!credential) throw new Error('missingToken');
      return verifyRepository(name, credential, signal);
    }, target => {
      destination = target;
      setSessionKey('githubRepo', target.name);
      message = '';
    }, failure, field);
  });

  get('publish').addEventListener('click', () => {
    if (!destination || busy || !reviewed() || !consent.checked) return;
    const credential = readCredential(field);
    if (!credential) { message = 'missingToken'; render(); field.focus(); return; }
    const snapshot = files();
    if (!snapshot) { get('status').focus(); return; }
    const target = destination;
    const {notification_channel: channel, schedule: frequency} = JSON.parse(snapshot.profile);
    const schedule = syncCron.checked ? frequency : null;
    destination = null;
    reset();
    return run('publishing', signal => publishProfile(target, credential, snapshot.profile, snapshot.resume, schedule, signal), commit => {
      if (typeof commit !== 'string' || !/^[a-f0-9]{40}$/i.test(commit)) throw new Error('githubRequest');
      if (Object.hasOwn(channelFields, channel)) published = {target: {...target, commit}, channel, profile: snapshot.profile};
      message = schedule === null ? 'published' : 'cronPublished';
    }, failure);
  });

  get('save-secrets').addEventListener('click', () => {
    const channel = selectedChannel();
    if (busy || !canProvision() || !channel || (secretsSaved && channel === published.channel) || !secretsConsent.checked) return;
    const source = published;
    const [identifier, secret] = channelFields[channel].map(id => get(id).value.trim() || getSessionKey(notifyKeyMap[id]));
    const tokenField = get('secrets-github-token');
    const credential = readCredential(tokenField);
    const enteredGemini = setupGeminiKey.value.trim();
    const geminiKey = saveGemini.checked ? (geminiSession.get() || enteredGemini) : null;
    if (geminiKey !== null && (!geminiKey || geminiKey.length > 512 || /\s/u.test(geminiKey))) {
      message = 'missingGeminiKey';
      render();
      setupGeminiKey.focus();
      return;
    }
    if (enteredGemini && geminiKey === enteredGemini) geminiSession.set(enteredGemini);
    if (channel !== 'none') {
      const [idField, secField] = channelFields[channel];
      if (identifier) setSessionKey(notifyKeyMap[idField], identifier);
      if (secret) setSessionKey(notifyKeyMap[secField], secret);
    }
    clearSecretInputs();
    if (!credential || (channel === 'none' ? geminiKey === null && channel === source.channel : !identifier || !secret)) {
      message = credential ? 'missingSecrets' : 'missingToken';
      render();
      (credential && channel !== 'none' ? get(channelFields[channel][0]) : tokenField).focus();
      return;
    }
    return run('savingSecrets', signal => saveNotificationSecrets(source, credential, channel, identifier, secret, geminiKey, signal), result => {
      published = result;
      secretsSaved = true;
      message = 'secretsSaved';
    }, error => setupFailure(error, 'secretsFailed'));
  });

  get('open-private-viewer').addEventListener('click', event => {
    const target = published?.target ?? destination;
    if (!target || event.defaultPrevented || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    try {
      // Only the same-tab viewer consumes this handoff. Never put the credential in the link.
      const handoff = {repo: target.name, token: githubToken || undefined};
      sessionStorage.setItem('ai_job_radar_handoff', JSON.stringify(handoff));
    } catch { /* Storage unavailable: the link still opens the reader. */ }
  });

  get('run-first-scan').addEventListener('click', () => {
    if (busy || !scanAvailable() || scanRequested) return;
    const {target} = published;
    const tokenField = get('scan-github-token');
    const credential = readCredential(tokenField);
    if (!credential) { message = 'missingToken'; render(); tokenField.focus(); return; }
    return run('dispatching', signal => dispatchFirstScan(target, credential, signal), runId => {
      scanRequested = true;
      actionsTarget = target.name;
      message = 'scanQueued';
      scanState = runId === null ? 'unavailable' : 'queued';
      if (runId === null) return;
      const controller = new AbortController();
      scanController = controller;
      void trackFirstScan(target, credential, runId, {signal: controller.signal, onStatus(state) {
        if (controller.signal.aborted) return;
        scanState = state;
        if (message === 'scanQueued' && state !== 'queued') message = '';
        render();
      }});
    }, error => {
      setupFailure(error, 'scanFailed');
      if (message !== 'setupTargetChanged') {
        actionsTarget = target.name;
        scanState = 'unavailable';
        scanRequested = true;
      }
    });
  });

  render();
  return {render, reset, clearSession, changeChannel() {
    if (!canProvision()) return false;
    if (busy) return true;
    clearSecretInputs();
    if (!scanRequested) message = '';
    render();
    return true;
  }, resetGeminiOptIn() {
    saveGemini.checked = false;
    setupGeminiKey.value = '';
    render();
  }};
}
