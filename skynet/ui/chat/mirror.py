"""Mirror windows: an independent live view of one existing conversation."""

from __future__ import annotations

from skynet.ui.chat.mirror_actions import (
    MirrorChatPageActions as MirrorChatPageActions,
)
from skynet.ui.chat.mirror_adapters import (
    MirrorComposerSurface as MirrorComposerSurface,
)
from skynet.ui.chat.mirror_adapters import (
    MirrorConversationSearchSurface as MirrorConversationSearchSurface,
)
from skynet.ui.chat.mirror_adapters import (
    MirrorMessageViewSurface as MirrorMessageViewSurface,
)
from skynet.ui.chat.mirror_adapters import (
    MirrorShellAdapter as MirrorShellAdapter,
)
from skynet.ui.chat.mirror_bindings import (
    MainChatViewBinding as MainChatViewBinding,
)
from skynet.ui.chat.mirror_bindings import (
    MirrorViewBinding as MirrorViewBinding,
)
from skynet.ui.chat.mirror_controller import (
    MirrorController as MirrorController,
)
from skynet.ui.chat.mirror_host import (
    READING_COLUMN_WIDTH as READING_COLUMN_WIDTH,
)
from skynet.ui.chat.mirror_host import (
    MirrorHost as MirrorHost,
)
from skynet.ui.chat.mirror_window import (
    MirrorWindow as MirrorWindow,
)
