/**
 * FreeRDP: A Remote Desktop Protocol Implementation
 *
 * Copyright 2014 Marc-Andre Moreau <marcandre.moreau@gmail.com>
 *
 * Licensed under the Apache License, Version 2.0 (the "License");
 * you may not use this file except in compliance with the License.
 * You may obtain a copy of the License at
 *
 *     http://www.apache.org/licenses/LICENSE-2.0
 *
 * Unless required by applicable law or agreed to in writing, software
 * distributed under the License is distributed on an "AS IS" BASIS,
 * WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
 * See the License for the specific language governing permissions and
 * limitations under the License.
 */

#include <freerdp/config.h>

#include <freerdp/log.h>

#include "shadow.h"

#include "shadow_channels.h"

#define TAG SERVER_TAG("shadow.channels")

static BOOL is_joined(rdpShadowClient* client, const char* name)
{
	return !name || WTSVirtualChannelManagerIsChannelJoined(client->vcm, name);
}

static BOOL open_encomsp(rdpShadowClient* client)
{
	return shadow_client_encomsp_init(client) >= 0;
}

static BOOL open_remdesk(rdpShadowClient* client)
{
	return shadow_client_remdesk_init(client) >= 0;
}

static BOOL open_rdpsnd(rdpShadowClient* client)
{
	return shadow_client_rdpsnd_init(client) >= 0;
}

static BOOL open_rdpgfx(rdpShadowClient* client)
{
	return shadow_client_rdpgfx_init(client) >= 0;
}

typedef struct
{
	const char* name;
	/* the static channel the client must have joined, or nullptr for a dynamic one */
	const char* joined;
	BOOL (*open)(rdpShadowClient* client);
	void (*close)(rdpShadowClient* client);
} ShadowChannel;

static const ShadowChannel CHANNELS[] = {
	{ "encomsp", ENCOMSP_SVC_CHANNEL_NAME, open_encomsp, shadow_client_encomsp_uninit },
	{ "remdesk", REMDESK_SVC_CHANNEL_NAME, open_remdesk, shadow_client_remdesk_uninit },
	{ "rdpsnd", RDPSND_CHANNEL_NAME, open_rdpsnd, shadow_client_rdpsnd_uninit },
	{ "audin", nullptr, shadow_client_audin_init, shadow_client_audin_uninit },
	{ "rdpgfx", nullptr, open_rdpgfx, shadow_client_rdpgfx_uninit },
};

/* Every channel is optional: one that does not open is closed again and the session goes on
 * without it (no sound, or the legacy graphics path), instead of dropping the client. */
UINT shadow_client_channels_post_connect(rdpShadowClient* client)
{
	for (size_t x = 0; x < ARRAYSIZE(CHANNELS); x++)
	{
		const ShadowChannel* channel = &CHANNELS[x];
		if (!is_joined(client, channel->joined))
			continue;
		if (channel->open(client))
		{
			WLog_INFO(TAG, "channel %s ready", channel->name);
			continue;
		}
		WLog_WARN(TAG, "channel %s did not open: the session goes on without it", channel->name);
		channel->close(client);
	}
	return CHANNEL_RC_OK;
}

void shadow_client_channels_free(rdpShadowClient* client)
{
	shadow_client_rdpgfx_uninit(client);
	shadow_client_audin_uninit(client);
	shadow_client_rdpsnd_uninit(client);
	shadow_client_remdesk_uninit(client);
	shadow_client_encomsp_uninit(client);
}
