import { useEffect, useState } from 'react';
import { CheckCircle2, XCircle, Loader2 } from 'lucide-react';
import { publishOAuthEvent } from '@/lib/integrations/oauth-events';
import { clearReturnTo, readReturnTo, resolveBackToAppPath, sanitizeInternalPath } from '@/lib/navigation/continuity';
import { publicAssetPath } from '@/lib/public-assets';

type CallbackStatus = 'loading' | 'success' | 'error';

/**
 * OAuth callback page for popup-based integrations.
 *
 * This page is opened in a popup window during the OAuth flow.
 * After OAuth completes, the provider returns here with connection info.
 *
 * We send a postMessage to the parent window and display a status message.
 */
export function IntegrationsCallback() {
  const [status, setStatus] = useState<CallbackStatus>('loading');
  const [message, setMessage] = useState<string>('Processing connection...');

  useEffect(() => {
    const handleCallback = () => {
      // Parse URL parameters
      const params = new URLSearchParams(window.location.search);

      // Tool-backed OAuth providers return these parameters after authorization.
      const connectionId = params.get('connection_id');
      // MCP OAuth callback (Pattern A) uses provider/status params.
      const provider = params.get('provider');
      const statusParam = params.get('status');
      const error = params.get('error');
      const errorDescription = params.get('error_description');
      const source = params.get('source') || undefined;
      const businessProfileId = params.get('business_profile_id') || undefined;
      const returnTo = params.get('return_to') || undefined;
      const pendingId = params.get('pending_id') || undefined;
      const safeReturnTo = sanitizeInternalPath(returnTo);
      const fallbackReturnTo = safeReturnTo || readReturnTo() || resolveBackToAppPath();
      const isMcpProvider = typeof provider === 'string' && provider.endsWith('_mcp');
      const attemptCloseWindow = () => {
        try {
          window.close();
        } catch {
          // ignore
        }
        // Some browsers require a second close attempt from same browsing context.
        window.setTimeout(() => {
          try {
            window.open('', '_self');
            window.close();
          } catch {
            // ignore
          }
        }, 80);
      };
      const navigateBackToReturn = () => {
        setTimeout(() => {
          clearReturnTo();
          attemptCloseWindow();
          // If this is not a script-closable popup, route back into the app.
          window.setTimeout(() => {
            window.location.replace(fallbackReturnTo);
          }, 200);
        }, 1200);
      };

      if (provider && statusParam) {
        const ok = statusParam === 'success';
        if (ok) {
          setStatus('success');
          setMessage('Connection successful! This window will close automatically.');
          const payloadBase = {
            provider,
            source,
            business_profile_id: businessProfileId,
            return_to: returnTo,
            pending_id: pendingId,
          };
          const oauthSuccessEvent = publishOAuthEvent({
            type: 'OAUTH_SUCCESS',
            connection_id: connectionId || undefined,
            ...payloadBase,
          });
          const mcpSuccessEvent = isMcpProvider
            ? publishOAuthEvent({
              type: 'MCP_OAUTH_SUCCESS',
              ...payloadBase,
            })
            : null;
          if (window.opener) {
            window.opener.postMessage(
              {
                type: 'OAUTH_SUCCESS',
                event_id: oauthSuccessEvent.event_id,
                connectionId: connectionId || undefined,
                provider,
                source,
                businessProfileId,
                returnTo,
                pendingId,
              },
              window.location.origin
            );
            if (mcpSuccessEvent) {
              window.opener.postMessage(
                {
                  // Back-compat: older listeners used ENGINEERING_OAUTH_*.
                  type: 'MCP_OAUTH_SUCCESS',
                  event_id: mcpSuccessEvent.event_id,
                  provider,
                  source,
                  businessProfileId,
                  returnTo,
                  pendingId,
                },
                window.location.origin
              );
            }
            navigateBackToReturn();
          } else {
            navigateBackToReturn();
          }
          return;
        }

        setStatus('error');
        setMessage(error || errorDescription || 'Authorization failed');
        const payloadBase = {
          provider,
          source,
          business_profile_id: businessProfileId,
          return_to: returnTo,
          pending_id: pendingId,
          error: errorDescription || error || 'Authorization failed',
        };
        const oauthErrorEvent = publishOAuthEvent({
          type: 'OAUTH_ERROR',
          ...payloadBase,
        });
        const mcpErrorEvent = isMcpProvider
          ? publishOAuthEvent({
            type: 'MCP_OAUTH_ERROR',
            ...payloadBase,
          })
          : null;
        if (window.opener) {
          window.opener.postMessage(
            {
              type: 'OAUTH_ERROR',
              event_id: oauthErrorEvent.event_id,
              error: errorDescription || error || 'Authorization failed',
              provider,
              source,
              businessProfileId,
              returnTo,
              pendingId,
              },
              window.location.origin
            );
          if (mcpErrorEvent) {
            window.opener.postMessage(
              {
                type: 'MCP_OAUTH_ERROR',
                event_id: mcpErrorEvent.event_id,
                provider,
                error: errorDescription || error || 'Authorization failed',
                source,
                businessProfileId,
                returnTo,
                pendingId,
              },
              window.location.origin
            );
          }
        } else {
          navigateBackToReturn();
        }
        return;
      }

      if (error) {
        // OAuth failed
        setStatus('error');
        setMessage(errorDescription || error || 'Authorization failed');
        const oauthErrorEvent = publishOAuthEvent({
          type: 'OAUTH_ERROR',
          error: errorDescription || error || 'Authorization failed',
          provider: provider || undefined,
          source,
          business_profile_id: businessProfileId,
          return_to: returnTo,
          pending_id: pendingId,
        });

        // Notify parent window
        if (window.opener) {
          window.opener.postMessage({
            type: 'OAUTH_ERROR',
            event_id: oauthErrorEvent.event_id,
            error: errorDescription || error,
            provider,
            source,
            businessProfileId,
            returnTo,
            pendingId,
          }, window.location.origin);
        } else {
          navigateBackToReturn();
        }
        return;
      }

      if (connectionId) {
        // OAuth successful
        setStatus('success');
        setMessage('Connection successful! This window will close automatically.');
        const oauthSuccessEvent = publishOAuthEvent({
          type: 'OAUTH_SUCCESS',
          connection_id: connectionId,
          provider: provider || undefined,
          source,
          business_profile_id: businessProfileId,
          return_to: returnTo,
          pending_id: pendingId,
        });

        // Notify parent window
        if (window.opener) {
          window.opener.postMessage({
            type: 'OAUTH_SUCCESS',
            event_id: oauthSuccessEvent.event_id,
            connectionId,
            provider,
            source,
            businessProfileId,
            returnTo,
            pendingId,
          }, window.location.origin);
          navigateBackToReturn();
        } else {
          navigateBackToReturn();
        }
        return;
      }

      // No parameters - might be a direct navigation
      setStatus('error');
      setMessage('Invalid callback. Please try connecting again from the app.');
    };

    // Small delay to ensure page is fully loaded
    setTimeout(handleCallback, 100);
  }, []);

  return (
    <div className="min-h-screen bg-white flex items-center justify-center p-4">
      <div className="bg-white rounded-2xl border border-slate-200 shadow-xl p-8 max-w-md w-full text-center">
        {/* Logo/Branding */}
        <div className="mb-6">
          <img
            src={publicAssetPath('icon-48.png')}
            alt="Stimulir"
            className="w-12 h-12 mx-auto"
          />
        </div>

        {/* Status Icon */}
        <div className="mb-4">
          {status === 'loading' && (
            <div className="w-16 h-16 mx-auto bg-primary/10 rounded-full flex items-center justify-center">
              <Loader2 className="w-8 h-8 text-primary animate-spin" />
            </div>
          )}
          {status === 'success' && (
            <div className="w-16 h-16 mx-auto bg-white border border-green-200 rounded-full flex items-center justify-center">
              <CheckCircle2 className="w-8 h-8 text-green-600" />
            </div>
          )}
          {status === 'error' && (
            <div className="w-16 h-16 mx-auto bg-red-100 rounded-full flex items-center justify-center">
              <XCircle className="w-8 h-8 text-red-600" />
            </div>
          )}
        </div>

        {/* Status Message */}
        <h2 className={`text-xl font-bold mb-2 ${
          status === 'success' ? 'text-green-700' :
          status === 'error' ? 'text-red-700' :
          'text-slate-900'
        }`}>
          {status === 'loading' && 'Processing...'}
          {status === 'success' && 'Connected!'}
          {status === 'error' && 'Connection Failed'}
        </h2>

        <p className="text-slate-600 mb-6">
          {message}
        </p>

        {/* Actions */}
        {status === 'error' && (
          <button
            onClick={() => {
              try {
                window.close();
              } catch {
                // ignore
              }
            }}
            className="px-6 py-2 bg-slate-100 text-slate-700 rounded-lg font-medium hover:bg-slate-200 transition-colors"
          >
            Close Window
          </button>
        )}

        {status === 'success' && !window.opener && (
          <p className="text-sm text-slate-500">
            You can close this window and return to the app.
          </p>
        )}
      </div>
    </div>
  );
}
