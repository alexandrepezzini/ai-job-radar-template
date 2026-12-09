"""Localized GitHub provisioning instructions and results."""

from core_setup import SecretsResult

PROVISIONING_STRINGS = {
    "en-US": {
        "pat_label": "Fine-grained GitHub token (optional)",
        "pat_hint": (
            "Create a short-lived fine-grained personal access token. Under Repository access, choose "
            "Only select repositories and select only your private AI Job Radar repository (the Git origin), "
            "not the public template. Under Repository permissions, set Secrets to Read and write and "
            "Metadata to Read-only. Grant Contents: Read and write if you publish your profile from the web wizard. "
            "Set Actions to Read and write only if you use Run workflows now. "
            "Leave this field blank for local setup only."
        ),
        "pat_denied": "Could not confirm a private GitHub origin with this fine-grained token. No changes were made.",
        "pat_manual": (
            "Local setup saved. Verify your repository is private before publishing; configure secrets manually."
        ),
        "pat_run": "Run workflows now? [y/N]: ",
        "pat_run_web": "Run workflows now",
        "pat_run_warning": (
            "The workflows use user_profile.json already published on the private repository's default branch, "
            "not the file saved locally by this wizard. Run only if that branch has the profile you want to use."
        ),
        "pat_saved": "All requested GitHub secrets saved.",
        "pat_failed": "GitHub secrets not fully saved. No workflows dispatched. Failed secrets: {names}.",
        "pat_triggered": "Workflows dispatched: {names}.",
        "pat_dispatch_failed": "Workflow dispatch not confirmed: {names}.",
    },
    "pt-BR": {
        "pat_label": "Token do GitHub com permissões granulares (opcional)",
        "pat_hint": (
            "Crie um token de acesso pessoal granular de curta duração. Em Repository access, escolha "
            "Only select repositories e selecione apenas seu repositório privado do AI Job Radar (o origin do Git), "
            "não o template público. Em Repository permissions, configure Secrets como Read and write e Metadata "
            "como Read-only. Conceda Contents: Read and write se for publicar o perfil pelo wizard web. "
            "Configure Actions como Read and write apenas se usar Executar os fluxos de trabalho agora. "
            "Deixe em branco para configurar apenas localmente."
        ),
        "pat_denied": "Não foi possível confirmar uma origem privada no GitHub com esse token. Nada foi alterado.",
        "pat_manual": "Configuração salva localmente. Confirme que o repositório é privado antes de publicar e configure os segredos manualmente.",  # noqa: E501
        "pat_run": "Executar os fluxos de trabalho agora? [s/N]: ",
        "pat_run_web": "Executar os fluxos de trabalho agora",
        "pat_run_warning": (
            "Os fluxos de trabalho usam o user_profile.json já publicado na branch padrão do repositório privado, "
            "não o arquivo salvo localmente por este assistente. "
            "Execute apenas se essa branch tiver o perfil desejado."
        ),
        "pat_saved": "Todos os segredos solicitados foram salvos no GitHub.",
        "pat_failed": "Nem todos os segredos foram salvos. Nenhum fluxo foi disparado. Segredos com falha: {names}.",
        "pat_triggered": "Fluxos de trabalho disparados: {names}.",
        "pat_dispatch_failed": "Disparo não confirmado para: {names}.",
    },
    "es-MX": {
        "pat_label": "Token de GitHub con permisos específicos (opcional)",
        "pat_hint": (
            "Crea un token de acceso personal de corta duración con permisos específicos. En Repository access, "
            "elige Only select repositories y selecciona solo tu repositorio privado de AI Job Radar (el origin "
            "de Git), no la plantilla pública. En Repository permissions, asigna Read and write a Secrets y "
            "Read-only a Metadata. Otorga Contents: Read and write si publicas el perfil desde el asistente web. "
            "Asigna Read and write a Actions solo si usas Ejecutar los flujos de trabajo ahora. "
            "Deja el campo en blanco si solo quieres configurar de forma local."
        ),
        "pat_denied": "No se pudo confirmar un origen privado en GitHub con este token. No se hicieron cambios.",
        "pat_manual": "Configuración guardada localmente. Verifica que el repositorio sea privado antes de publicar y configura los secretos manualmente.",  # noqa: E501
        "pat_run": "¿Ejecutar los flujos de trabajo ahora? [s/N]: ",
        "pat_run_web": "Ejecutar los flujos de trabajo ahora",
        "pat_run_warning": (
            "Los flujos de trabajo usan el user_profile.json ya publicado en la rama predeterminada del repositorio "
            "privado, no el archivo guardado localmente por este asistente. Ejecútalos solo si esa rama tiene "
            "el perfil que quieres usar."
        ),
        "pat_saved": "Se guardaron todos los secretos solicitados en GitHub.",
        "pat_failed": "No se guardaron todos los secretos. No se ejecutó ningún flujo. Secretos con errores: {names}.",
        "pat_triggered": "Flujos de trabajo iniciados: {names}.",
        "pat_dispatch_failed": "No se confirmó el inicio de: {names}.",
    },
}


_PUBLICATION_RESULTS = {
    "en-US": {
        "published": "Profile files published to the confirmed private repository and branch.",
        "failed": "Profile publication was not confirmed. No workflows dispatched.",
    },
    "pt-BR": {
        "published": "Arquivos do perfil publicados no repositório privado e na branch confirmados.",
        "failed": "A publicação do perfil não foi confirmada. Nenhum fluxo foi disparado.",
    },
    "es-MX": {
        "published": "Archivos del perfil publicados en el repositorio privado y la rama confirmados.",
        "failed": "No se confirmó la publicación del perfil. No se inició ningún flujo.",
    },
}


def provisioning_messages(locale: str, result: SecretsResult) -> list[str]:
    copy = PROVISIONING_STRINGS[locale]
    messages = [copy["pat_saved"]] if result["secrets_saved"] else [
        copy["pat_failed"].format(names=", ".join(result["failed_secrets"]))
    ]
    if status := result.get("publication_status"):
        messages.append(_PUBLICATION_RESULTS[locale][status])
    if not result["secrets_saved"]:
        return messages
    if result["triggered"]:
        messages.append(copy["pat_triggered"].format(names=", ".join(result["triggered"])))
    if result["failed_workflows"]:
        messages.append(copy["pat_dispatch_failed"].format(names=", ".join(result["failed_workflows"])))
    return messages
