(() => {
    const loginButton = document.querySelector('[data-passkey-login]');
    const settings = document.querySelector('[data-passkey-settings]');
    if (!loginButton && !settings) return;

    const toBuffer = value => {
        const normalized = value.replace(/-/g, '+').replace(/_/g, '/');
        const binary = atob(normalized + '='.repeat((4 - normalized.length % 4) % 4));
        return Uint8Array.from(binary, char => char.charCodeAt(0)).buffer;
    };

    const fromBuffer = buffer => {
        const bytes = new Uint8Array(buffer);
        let binary = '';
        for (let index = 0; index < bytes.length; index += 1) binary += String.fromCharCode(bytes[index]);
        return btoa(binary).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/g, '');
    };

    const request = async (url, payload, csrf = null) => {
        const headers = {'Content-Type': 'application/json'};
        if (csrf) headers['X-CSRF-Token'] = csrf;
        const response = await fetch(url, {
            method: 'POST', headers, credentials: 'same-origin', body: JSON.stringify(payload),
        });
        const data = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(data.detail || 'Не удалось выполнить операцию');
        return data;
    };

    const creationPublicKey = options => ({
        ...options,
        challenge: toBuffer(options.challenge),
        user: {...options.user, id: toBuffer(options.user.id)},
        excludeCredentials: (options.excludeCredentials || []).map(item => ({...item, id: toBuffer(item.id)})),
    });

    const requestPublicKey = options => ({
        ...options,
        challenge: toBuffer(options.challenge),
        allowCredentials: (options.allowCredentials || []).map(item => ({...item, id: toBuffer(item.id)})),
    });

    const registrationJSON = credential => ({
        id: credential.id,
        rawId: fromBuffer(credential.rawId),
        type: credential.type,
        authenticatorAttachment: credential.authenticatorAttachment,
        clientExtensionResults: credential.getClientExtensionResults(),
        response: {
            clientDataJSON: fromBuffer(credential.response.clientDataJSON),
            attestationObject: fromBuffer(credential.response.attestationObject),
            transports: credential.response.getTransports ? credential.response.getTransports() : [],
        },
    });

    const authenticationJSON = credential => ({
        id: credential.id,
        rawId: fromBuffer(credential.rawId),
        type: credential.type,
        authenticatorAttachment: credential.authenticatorAttachment,
        clientExtensionResults: credential.getClientExtensionResults(),
        response: {
            clientDataJSON: fromBuffer(credential.response.clientDataJSON),
            authenticatorData: fromBuffer(credential.response.authenticatorData),
            signature: fromBuffer(credential.response.signature),
            userHandle: credential.response.userHandle ? fromBuffer(credential.response.userHandle) : null,
        },
    });

    const showError = (element, error) => {
        element.textContent = error.name === 'NotAllowedError'
            ? 'Операция отменена или время ожидания истекло'
            : error.message;
    };

    if (loginButton) {
        const status = document.querySelector('[data-passkey-status]');
        loginButton.addEventListener('click', async () => {
            loginButton.disabled = true;
            status.textContent = 'Подтвердите вход на устройстве…';
            try {
                const preauthToken = document.querySelector('[name="preauth_token"]').value;
                const common = {
                    preauth_token: preauthToken,
                    next: loginButton.dataset.next,
                    admin_only: loginButton.dataset.adminOnly === '1',
                };
                const options = await request('/login/passkey/options', common);
                const credential = await navigator.credentials.get({
                    publicKey: requestPublicKey(options.publicKey),
                });
                const result = await request('/login/passkey/verify', {
                    ...common, state: options.state, credential: authenticationJSON(credential),
                });
                window.location.assign(result.redirect);
            } catch (error) {
                showError(status, error);
                loginButton.disabled = false;
            }
        });
    }

    if (settings) {
        const status = settings.querySelector('[data-passkey-settings-status]');
        const registerButton = settings.querySelector('[data-passkey-register]');
        registerButton.addEventListener('click', async () => {
            registerButton.disabled = true;
            status.textContent = 'Создайте passkey на устройстве…';
            try {
                const csrf = settings.dataset.csrf;
                const options = await request('/account/security/passkeys/register/options', {}, csrf);
                const credential = await navigator.credentials.create({
                    publicKey: creationPublicKey(options.publicKey),
                });
                await request('/account/security/passkeys/register/verify', {
                    state: options.state,
                    credential: registrationJSON(credential),
                    nickname: settings.querySelector('[data-passkey-name]').value,
                }, csrf);
                window.location.reload();
            } catch (error) {
                showError(status, error);
                registerButton.disabled = false;
            }
        });

        settings.querySelector('[data-passkey-list]').addEventListener('click', async event => {
            const button = event.target.closest('[data-passkey-delete]');
            if (!button) return;
            button.disabled = true;
            try {
                await request('/account/security/passkeys/delete', {
                    credential_id: button.dataset.passkeyDelete,
                    current_password: settings.querySelector('[data-passkey-current-password]')?.value || '',
                }, settings.dataset.csrf);
                settings.querySelector(`[data-passkey-item="${button.dataset.passkeyDelete}"]`).remove();
                status.textContent = 'Passkey удалён';
            } catch (error) {
                showError(status, error);
                button.disabled = false;
            }
        });
    }

    if (!window.PublicKeyCredential || !navigator.credentials) {
        document.querySelectorAll('[data-passkey-login], [data-passkey-register]').forEach(button => {
            button.disabled = true;
        });
        document.querySelectorAll('[data-passkey-status], [data-passkey-settings-status]').forEach(element => {
            element.textContent = 'Этот браузер не поддерживает passkeys';
        });
    }
})();
