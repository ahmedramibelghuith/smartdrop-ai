import { defineConfig } from 'wxt';

export default defineConfig({
  modules: ['@wxt-dev/module-react'],
  manifest: {
    name: 'SmartDrop AI',
    description: 'Suggests a filename and destination for every download.',
    // The public key pins the extension ID to ikcamoifjeihennbcoceajoolagbahnk,
    // which is the only origin the native messaging host accepts.
    // Keep it in step with EXTENSION_ID in backend/src/smartdrop/register.py.
    key: 'MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEAjFKPTGRjn7901ExmWP7KbO/twi+pF2UhA6vPjNv/4Ow5rqC/P95DrXRyRo16U4LK3A3bo29URgUqb7u2K1bc33bUEVyTqijRD+pnA9MPAD/eCm0IkYL0LPRZsMLL3bt1zumTInwmBus4ExQW5O/3b1FXNTw8FI8lkkhQKczFYqq1jnCI6CDIdRE8JNt4XO2RBlnyz0q9Crelz1s7aOudHswblVE6v14W9/729fBJ1PW+in+mrq1yiCsx/vHKPlQnRDx19/Al+OgcKrsJ0oX/3UOGq1mb9rGIhogcDaJuRWU06TOex6ODdt/Ywa6sYRJJxGjQ0Oc67Bk5Fn3cV73DuwIDAQAB',
    permissions: ['downloads', 'nativeMessaging', 'storage', 'notifications'],
    minimum_chrome_version: '127',
    action: { default_title: 'SmartDrop AI' },
  },
});
