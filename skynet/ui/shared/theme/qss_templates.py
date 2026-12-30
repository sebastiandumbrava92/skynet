"""QSS template data shared by the stylesheet builder."""

from string import Template

_THEME_TEMPLATE = Template(r"""
QWidget { font-family: "$ui_font"; font-size: 13px; color: $text; }
QMainWindow, QDialog { background: $sidebar; }
QWidget#appShell { background: $sidebar; }
QWidget#sidebar { background: $sidebar; border: none; }
QWidget#workspaceSurface { background: $canvas; border: 1px solid $border; border-radius: 16px; }
QFrame#topbar { background: transparent; border: none; border-bottom: 1px solid $border; }
QLabel { background: transparent; border: none; }
QLabel#brand { font-size: 20px; font-weight: 650; letter-spacing: 0.6px; }
QLabel#brandNote { color: $text_faint; font-size: 10px; letter-spacing: 0.3px; }
QLabel#muted, QLabel#dialogNote, QLabel#inspectContextNote { color: $text_muted; font-size: 12px; }
QLabel#eyebrow, QLabel#dashboardOverline { color: $text_faint; font-size: 10px; font-weight: 600; letter-spacing: 1.6px; }
QLabel#themeGroupTitle { color: $text_faint; font-size: 10px; font-weight: 600; letter-spacing: 1.2px; }
QLabel#pageTitle { font-size: 14px; font-weight: 600; }
QLabel#workspaceCrumb { color: $text_faint; font-size: 12px; }
QLabel#workspaceSlash { color: $text_disabled; font-size: 13px; }
QLabel#sectionTitle { font-size: 17px; font-weight: 600; letter-spacing: -0.3px; }
QLabel#heroTitle { font-size: 43px; font-weight: 500; letter-spacing: -1.8px; }
QLabel#heroText { color: $text_muted; font-size: 14px; }
QLabel#welcomeTitle { font-size: 28px; font-weight: 500; letter-spacing: -1.3px; }
QLabel#welcomeText { color: $text_muted; font-size: 14px; }
QLabel#welcomeMeta { color: $text_faint; font-size: 11px; padding: 4px 0; }
QLabel#statValue { font-size: 27px; font-weight: 500; letter-spacing: -0.8px; }
QLabel#statLabel { color: $text_muted; font-size: 11px; font-weight: 500; }
QLabel#statHint { color: $text_faint; font-size: 10px; }
QLabel#statIcon { background: $surface_alt; border: 1px solid $border; border-radius: 10px; }
QLabel#suggestionTitle { font-size: 13px; font-weight: 600; }
QLabel#suggestionText { color: $text_muted; font-size: 12px; }
QLabel#suggestionNumber { color: $text_disabled; font-size: 11px; font-family: "$mono_font"; }
QLabel#suggestionArrow { color: $text_faint; }
QLabel#dialogTitle { font-size: 22px; font-weight: 600; letter-spacing: -0.5px; }
QLabel#eventTitle { font-size: 12px; font-weight: 600; }
QLabel#eventPath { color: $text_muted; font-family: "$mono_font"; font-size: 11px; }
QLabel#eventMeta { color: $text_faint; font-size: 11px; }
QLabel#roleLabel { color: $text; font-size: 12px; font-weight: 600; }
QLabel#messageModel { color: $text_faint; font-size: 11px; }
QLabel#userText { font-size: 14px; }
QPushButton#promptToggle {
    background: transparent; color: $text_muted; border: 1px solid transparent;
    border-radius: 7px; padding: 3px 7px 3px 5px; font-size: 11px; font-weight: 600;
    text-align: left;
}
QPushButton#promptToggle:hover {
    color: $text; background: $surface_hover; border-color: $border;
}
QPushButton#promptToggle:pressed { background: $surface_raised; }
QLabel#avatar { background: $surface_alt; border: 1px solid $border; border-radius: 9px; }
QLabel#userAvatar { background: $surface_raised; color: $text_muted; border: 1px solid $border; border-radius: 9px; font-size: 11px; }
QLabel#emptyIcon { color: $text_faint; }
QLabel#kbd { background: $kbd_bg; color: $kbd_text; border: 1px solid $border; border-radius: 4px; padding: 2px 5px; font-size: 10px; }
QLabel#statusCardTitle { font-size: 12px; font-weight: 600; }
QLabel#statusCardMeta { color: $text_faint; font-size: 11px; }
QLabel#statusDot { background: $text_disabled; border-radius: 3px; min-width: 6px; max-width: 6px; min-height: 6px; max-height: 6px; }
QLabel#statusDot[state="ok"] { background: $success; }
QLabel#statusDot[state="warn"] { background: $warning; }
QLabel#statusDot[state="error"] { background: $danger; }
QLabel#selectorCaption { color: $text_faint; font-size: 10px; font-weight: 500; padding-left: 12px; }
QLabel#composerHint { color: $text_faint; font-size: 10px; padding: 4px 0; }
QLabel#agentContextNote { color: $text_faint; font-size: 11px; padding: 2px 4px; }
QLabel#responseNotice { color: $text_muted; font-size: 12px; }
QLabel#responseError, QLabel#connectionNotice { background: $danger_bg; color: $danger; border: 1px solid $danger_border; border-radius: 8px; padding: 12px 14px; }
QLabel#approvalNote { background: $warning_bg; color: $warning; border: 1px solid $warning_border; border-radius: 8px; padding: 10px 12px; }

QPushButton, QComboBox, QLineEdit, QPlainTextEdit, QSpinBox, QDoubleSpinBox {
    background: $surface; border: 1px solid $border; border-radius: 7px;
    padding: 8px 12px; color: $text; selection-background-color: $selection; selection-color: $text;
}
QPushButton { font-size: 12px; font-weight: 500; }
QPushButton:hover, QComboBox:hover { background: $surface_hover; border-color: $border_strong; }
QPushButton:pressed { background: $surface_raised; }
QPushButton:disabled, QComboBox:disabled, QLineEdit:disabled, QPlainTextEdit:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled { color: $text_disabled; background: $surface; border-color: $border; }
QLineEdit#projectSearch { border: 1px solid $border; }
QPushButton#primary, QPushButton#sidebarNewChat { background: $accent; color: $accent_text; border: 1px solid $accent; border-radius: 8px; padding: 9px 16px; font-weight: 600; }
QPushButton#primary:hover, QPushButton#sidebarNewChat:hover { background: $accent_hover; border-color: $accent_hover; }
QPushButton#primary:pressed, QPushButton#sidebarNewChat:pressed { background: $accent_pressed; border-color: $accent_pressed; }
QPushButton#primary:disabled, QPushButton#sidebarNewChat:disabled { background: $surface_raised; color: $text_disabled; border-color: $border; }
QPushButton#sidebarNewChat { text-align: left; }
QFrame#composerShell QPushButton#primary { padding: 0; border-radius: 9px; font-size: 13px; }
QFrame#composerShell[focus="true"] { border-color: $accent_alt; }
QFrame#composerShell[dropActive="true"] { background: $accent_soft; border: 1px dashed $accent_alt; }
QFrame#attachmentCard { background: $surface; border: 1px solid $border; border-radius: 10px; }
QFrame#attachmentCard:hover { background: $surface_raised; border-color: $border_strong; }
QLabel#attachmentIconTile { background: $accent_soft; border: 1px solid $border_strong; border-radius: 6px; }
QLabel#attachmentName { color: $text; font-size: 11px; font-weight: 600; }
QPushButton#attachmentRemove { background: transparent; border: 1px solid transparent; border-radius: 4px; padding: 0; }
QPushButton#attachmentRemove:hover { background: $surface_hover; border-color: $border; }
QWidget#attachmentSummary { background: transparent; border: none; }
QLabel#attachmentSummaryLabel { color: $text_muted; font-size: 10px; font-weight: 600; letter-spacing: 0.3px; }
QPushButton#attachmentClear { background: transparent; color: $text_faint; border: 1px solid transparent; border-radius: 6px; padding: 3px 7px; font-size: 10px; font-weight: 600; }
QPushButton#attachmentClear:hover { color: $text; background: $surface_raised; border-color: $border; }
QLabel#attachmentBadge { background: $accent; color: $accent_text; border: 2px solid $surface_alt; border-radius: 9px; font-size: 9px; font-weight: 700; }
QDialog#contextDialog { background: $sidebar; }
QDialog#connectionDialog { background: $sidebar; }
QFrame#contextPreviewPane { background: $surface; border: 1px solid $border; border-radius: 10px; }
QLabel#contextPreviewName { color: $text; font-size: 12px; font-weight: 600; }
QLabel#contextPreviewMeta { color: $text_faint; font-size: 10px; }
QLabel#contextSummary { color: $text_muted; background: $surface; border: 1px solid $border; border-radius: 8px; padding: 4px 9px; font-size: 10px; }
QListWidget#contextFileList { background: $surface; border: 1px solid $border; border-radius: 10px; padding: 6px; }
QListWidget#contextFileList::item { padding: 9px 10px; border-radius: 7px; }
QListWidget#contextFileList::item:hover { background: $surface_alt; }
QListWidget#contextFileList::item:selected { background: $surface_raised; color: $text; }
QPushButton#stopControl { background: $surface_raised; border: 1px solid $border_strong; border-radius: 9px; padding: 0; min-width: 32px; max-width: 32px; min-height: 32px; max-height: 32px; }
QPushButton#stopControl:hover { background: $danger_bg; border-color: $danger_border; }
QPushButton#danger { background: $danger_bg; color: $danger; border-color: $danger_border; }
QPushButton#danger:hover { background: $danger; color: $accent_text; }
QLabel#mirrorMeta { color: $text_faint; font-size: 11px; }
QPushButton#mirrorGlyph { background: transparent; border: 1px solid transparent; border-radius: 16px; padding: 0; }
QPushButton#mirrorGlyph:hover { background: $surface_alt; border-color: $border; }
QPushButton#mirrorGlyph[mirrorActive="true"] { background: $accent_soft; border-color: transparent; }
QPushButton#quiet, QPushButton#toolbarButton { background: transparent; color: $text_muted; border: 1px solid transparent; padding: 6px 9px; }
QPushButton#quiet:hover, QPushButton#toolbarButton:hover { color: $text; background: $surface_alt; border-color: transparent; }
QPushButton#quiet:disabled { color: $text_disabled; background: transparent; border-color: transparent; }
QPushButton#graphTurnChip { background: transparent; color: $text_muted; border: 1px solid $border; border-radius: 9px; padding: 3px 9px; }
QPushButton#graphTurnChip:hover { color: $text; background: $surface_alt; border-color: $border_strong; }
QPushButton#graphTurnChip:checked { color: $text; background: $surface_alt; border-color: $border_strong; }
QPushButton#iconButton { background: transparent; border: 1px solid transparent; border-radius: 7px; padding: 6px; min-width: 18px; }
QPushButton#iconButton::menu-indicator { image: none; width: 0; }
QPushButton#iconButton:hover { background: $surface_alt; border-color: $border; }
QFrame#composerShell QPushButton#iconButton:hover { background: $surface_hover; border-color: $border_strong; }
QPushButton#dictateButton { background: transparent; border: 1px solid transparent; border-radius: 9px; padding: 0; }
QPushButton#dictateButton:hover { background: $surface_hover; border-color: $border_strong; }
QPushButton#dictateButton:pressed { background: $surface_raised; }
QPushButton#dictateButton[dictateState="starting"] { background: $surface_hover; border-color: $accent_alt; }
QPushButton#dictateButton[dictateState="listening"] { background: $danger_bg; border-color: $danger; }
QPushButton#dictateButton[dictateState="listening"]:hover { background: $danger; border-color: $danger; }
QPushButton#dictateButton[dictateState="finalizing"],
QPushButton#dictateButton[dictateState="finalizing"]:disabled { background: $danger_bg; border-color: $danger_border; }
QFrame#userMessage QPushButton#iconButton:hover { background: $surface_hover; border-color: $border_strong; }
QFrame#assistantMessage QPushButton#iconButton:hover { background: $surface_hover; border-color: $border_strong; }
QPushButton#copyGlyph { background: transparent; border: none; border-radius: 0; padding: 0; }
QPushButton#copyGlyph:hover, QPushButton#copyGlyph:pressed,
QPushButton#copyGlyph:focus, QPushButton#copyGlyph:disabled {
    background: transparent; border: none; padding: 0;
}
QPushButton#menuGlyph { background: transparent; border: none; border-radius: 0; padding: 0; }
QPushButton#menuGlyph::menu-indicator { image: none; width: 0; }
QPushButton#menuGlyph:hover, QPushButton#menuGlyph:pressed,
QPushButton#menuGlyph:focus, QPushButton#menuGlyph:disabled,
QPushButton#menuGlyph:open {
    background: transparent; border: none; padding: 0;
}
QPushButton#dismissButton, QPushButton#dismissButton:hover, QPushButton#dismissButton:pressed { background: transparent; border: none; padding: 0; }
QWidget#recentChatRow { background: transparent; border: 1px solid transparent; border-radius: 7px; }
QWidget#recentChatRow:hover { background: $surface_alt; }
/* The selected row must contrast with both the sidebar and the floating
   Recents popup. Presentation styles paint the sidebar with $overlay, which
   equals $sidebar_active in some palettes, and a hovered selection must not
   fall back to the unselected hover color. */
QWidget#recentChatRow[active="true"] {
    background: $accent_soft;
}
QWidget#recentChatRow[active="true"]:hover {
    background: $accent_soft;
}
QPushButton#recentChatOpen { background: transparent; border: none; border-radius: 0; padding: 0; }
QFrame#recentsPopup { background: $overlay; border: 1px solid $border_strong; border-radius: 10px; }
QFrame#activityPopup { background: $overlay; border: 1px solid $border_strong; border-radius: 12px; }
QLabel#activityPopupTitle { font-size: 13px; font-weight: 600; letter-spacing: -0.1px; }
QLabel#activityBadge { background: $accent; color: $accent_text; border: 2px solid $canvas; border-radius: 7px; padding: 0; font-size: 8px; font-weight: 700; }
QLabel#activityCount { color: $text_muted; background: $surface_raised; border: 1px solid $border; border-radius: 8px; padding: 0 6px; font-size: 9px; font-weight: 600; }
QScrollArea#activityScroll { background: transparent; border: none; }
QScrollArea#activityScroll > QWidget > QWidget { background: transparent; }
QFrame#savedPromptsPopup { background: $overlay; border: 1px solid $border_strong; border-radius: 10px; }
QLineEdit#savedPromptEntry { background: $surface; border: 1px solid $border; border-radius: 7px; padding: 7px 10px; }
QPushButton#savedPromptAdd { background: $surface_raised; border: 1px solid $border_strong; border-radius: 7px; padding: 0; }
QPushButton#savedPromptAdd:hover { background: $surface_hover; border-color: $accent_alt; }
QFrame#savedPromptRow { background: $surface; border: 1px solid $border; border-radius: 8px; }
QFrame#savedPromptRow:hover { background: $surface_raised; border-color: $border_strong; }
QLabel#savedPromptText { color: $text; font-size: 12px; }
QLabel#savedPromptEmpty { color: $text_muted; font-size: 11px; padding: 8px 4px; }
QPushButton#savedPromptAction { background: transparent; border: 1px solid transparent; border-radius: 6px; padding: 0; }
QPushButton#savedPromptAction:hover { background: $surface_alt; border-color: $border; }
QScrollArea#savedPromptsScroll { background: transparent; border: none; }
QFrame#promptForm { background: $surface; border: 1px solid $border; border-radius: 12px; }
QFrame#promptCard { background: $surface; border: 1px solid $border; border-radius: 12px; }
QFrame#promptCard:hover { background: $surface_raised; border-color: $border_strong; }
QFrame#promptCard:focus { border-color: $accent; }
QLabel#promptCardName { color: $text; font-size: 14px; font-weight: 600; }
QLabel#promptCardContent { color: $text_muted; font-size: 12px; }
QLabel#promptCategoryHeading { color: $text_faint; font-size: 11px; font-weight: 700; letter-spacing: 1.4px; }
QLabel#promptLibraryEmpty { color: $text_muted; font-size: 12px; padding: 8px 2px; }
QScrollArea#savedPromptsScroll > QWidget > QWidget { background: transparent; }
QLabel#recentEmptyTitle { color: $text_muted; font-size: 11px; font-weight: 600; }
QLabel#recentEmptyText { color: $text_faint; font-size: 10px; }
QLabel#recentGroup { color: $text_faint; font-size: 9px; font-weight: 600; padding: 2px 9px 3px; }
QPushButton#iconButton:checked { background: $accent_soft; border-color: $border_strong; }
QPushButton#nav, QPushButton#railNav { background: transparent; color: $text_muted; border: 1px solid transparent; border-radius: 7px; padding: 8px 12px; text-align: left; font-size: 13px; font-weight: 500; }
QPushButton#nav:hover, QPushButton#railNav:hover { background: $surface_alt; color: $text; }
QPushButton#nav:checked, QPushButton#railNav:checked { background: $sidebar_active; color: $text; }
QPushButton#nav:checked:hover, QPushButton#railNav:checked:hover { background: $surface_alt; }
QWidget#sidebar[collapsed="true"] QPushButton#nav, QWidget#sidebar[collapsed="true"] QPushButton#sidebarNewChat { text-align: center; padding: 8px 0; }
QPushButton#filterChip { background: transparent; border: 1px solid transparent; color: $text_muted; border-radius: 6px; padding: 6px 12px; font-size: 12px; }
QPushButton#filterChip:hover { color: $text; background: $surface_alt; }
QPushButton#filterChip:checked { color: $text; border-color: $border; background: $surface_raised; }
QPushButton#historyFilter { background: transparent; border: none; color: $text_muted; border-radius: 6px; padding: 6px 12px; font-size: 12px; font-weight: 500; }
QPushButton#historyFilter:hover { color: $text; background: $surface_alt; }
QPushButton#historyFilter:checked { color: $text; background: $selection; font-weight: 600; }
QPushButton#statusPill { background: transparent; color: $text_muted; border: 1px solid transparent; border-radius: 6px; padding: 3px 6px; font-size: 11px; }
QPushButton#statusPill:hover { background: $surface_alt; }
QPushButton#statusPill[state="ok"] { color: $success; }
QPushButton#statusPill[state="warn"] { color: $warning; }
QPushButton#statusPill[state="error"] { color: $danger; }
QPushButton#themeSwatch { background: transparent; border: none; padding: 0; }
QPushButton#motionOption { background: transparent; border: none; padding: 0; }
QPushButton#choiceCard { background: $surface; border: 1px solid $border; border-radius: 12px; padding: 0; text-align: left; }
QPushButton#choiceCard:hover { background: $surface_alt; border-color: $border_strong; }
QPushButton#choiceCard:checked { background: $accent_soft; border: 2px solid $accent; }
QPushButton#choiceCard:checked:hover { background: $accent_soft_hover; border-color: $accent; }
QPushButton#choiceChip { background: $surface; color: $text_muted; border: 1px solid $border; border-radius: 7px; padding: 7px 14px; font-size: 12px; font-weight: 500; }
QPushButton#choiceChip:hover { color: $text; background: $surface_alt; border-color: $border_strong; }
QPushButton#choiceChip:checked { color: $text; background: $accent_soft; border-color: $accent; }
QPushButton#choiceChip:disabled, QPushButton#choiceChip:checked:disabled { color: $text_disabled; background: $surface; border-color: $border; }
QPushButton#jumpPill { background: $overlay; color: $text; border: 1px solid $border_strong; border-radius: 16px; padding: 8px 16px; }
QPushButton#jumpPill[unread="true"] { background: $accent; color: $accent_text; border-color: $accent; }
QPushButton#pinnedRowHeader { background: $overlay; color: $text_muted; border: 1px solid $border_strong; border-radius: 13px; padding: 4px 12px 4px 9px; font-size: 12px; }
QPushButton#pinnedRowHeader:hover { background: $surface_raised; color: $text; }
QPushButton#pinnedRowHeader:focus { border-color: $accent; color: $text; }
QComboBox#chatSelector { background: transparent; border: 1px solid transparent; border-radius: 6px; padding: 7px 36px 7px 12px; font-size: 12px; font-weight: 500; }
QComboBox#chatSelector:hover { background: $surface_alt; border-color: transparent; }
QComboBox { padding-right: 32px; }
QComboBox::drop-down { border: none; width: 22px; }
QComboBox::down-arrow { image: none; width: 0; height: 0; }
QComboBox QAbstractItemView { background: $overlay; border: 1px solid $border_strong; color: $text; padding: 6px; outline: none; selection-background-color: $surface_raised; }
QComboBox QAbstractItemView::item { padding: 9px 12px; min-height: 23px; }
QWidget#dropdownPopup, QDialog#modelPopup { background: $overlay; color: $text; border: 1px solid $border_strong; border-radius: 0; }
QListView#dropdownMenu, QListWidget#modelPopupResults { background: $overlay; color: $text; border: none; border-radius: 0; padding: 4px; outline: none; font-size: 12px; selection-background-color: $surface_raised; selection-color: $text; }
QListWidget#modelPopupResults::item { background: $overlay; color: $text; padding: 8px 10px; margin: 0; min-height: 22px; border: none; border-radius: 4px; }
QListWidget#modelPopupResults::item:hover, QListWidget#modelPopupResults::item:selected { background: $surface_raised; color: $text; }
QLineEdit#modelPopupSearch { background: $surface; color: $text; border: 1px solid $border; border-radius: 6px; padding: 8px 10px; }
QListView#dropdownMenu::item { padding: 8px 10px; min-height: 22px; border: none; border-radius: 4px; }
QListView#dropdownMenu::item:hover, QListView#dropdownMenu::item:selected { background: $surface_raised; color: $text; }

QFrame#card, QFrame#panel, QFrame#settingsCard { background: $surface; border: 1px solid $border; border-radius: 12px; }
QFrame#settingsSection { background: transparent; border: none; border-bottom: 1px solid $border; border-radius: 0; }
QFrame#settingsSection[last="true"] { border-bottom: none; }
QFrame#card[state="error"] { border-color: $danger_border; }
QFrame#card[active="true"] { background: $surface_raised; border-color: $accent_alt; }
QFrame#modelRow { background: transparent; border: none; border-bottom: 1px solid $border; border-radius: 0; }
QFrame#modelRow:hover { background: $surface_alt; }
QFrame#modelRow[last="true"] { border-bottom: none; }
QLabel#rowTitle { color: $text; font-size: 14px; font-weight: 600; }
QLabel#groupTitle { color: $text_muted; font-size: 11px; font-weight: 600; }
QLabel#inlineError { color: $danger; font-size: 11px; }
QFrame#subtlePanel { background: transparent; border: none; border-bottom: 1px solid $border; border-radius: 0; }
QFrame#subtlePanel:hover { border-color: $border_strong; }
QFrame#heroCard, QFrame#welcomeHero, QFrame#pageIntro { background: transparent; border: none; }
QFrame#statsStrip { background: $surface; border: 1px solid $border; border-radius: 12px; }
QFrame#statTile { background: transparent; border: none; }
QFrame#toolbarGroup { background: transparent; border: none; border-bottom: 1px solid $border; border-radius: 0; }
QFrame#historyToolbar { background: transparent; border: none; border-bottom: 1px solid $border; border-radius: 0; }
QFrame#historyToolbar QLineEdit#historySearch { background: $surface; }
QFrame#providerToolbar { background: transparent; border: none; border-bottom: 1px solid $border; border-radius: 0; }
QFrame#providerForm { background: transparent; border: none; border-radius: 0; }
QFrame#historyEmpty { background: transparent; border: none; }
QLabel#sessionCount { color: $text_muted; background: $surface; border: none; border-radius: 9px; padding: 3px 8px; font-size: 10px; }
QLabel#recentsCount { color: $text_muted; background: $surface_raised; border: none; border-radius: 6px; padding: 0px 5px; font-size: 10px; font-weight: 600; }
QLabel#railOverflowBadge { color: $text_muted; background: $surface_alt; border: 1px solid $border; border-radius: 7px; padding: 0px 3px; font-size: 8px; font-weight: 700; }
QPushButton#sidebarLink { background: transparent; color: $text_faint; border: 1px solid transparent; border-radius: 5px; padding: 2px 4px; font-size: 10px; font-weight: 600; }
QPushButton#sidebarLink:hover { color: $text; background: $surface_alt; }
QFrame#sidebarStatus, QFrame#sidebarCard { background: $surface; border: 1px solid $border; border-radius: 9px; }
QFrame#navRail { background: transparent; border: none; }
QFrame#divider { background: $border; border: none; min-height: 1px; max-height: 1px; }
QFrame#vDivider { background: $border; border: none; min-width: 1px; max-width: 1px; }
QFrame#setupCard { background: $surface; border: 1px solid $border_strong; border-radius: 10px; }
QLabel#setupTitle { font-size: 13px; font-weight: 600; }
QLabel#setupText { color: $text_muted; font-size: 12px; }
QFrame#userMessage { background: $surface; border: 1px solid $border; border-radius: 13px; }
QFrame#userMessage[turnFocus="true"] { border: 2px solid $accent; }
QFrame#assistantMessage { background: transparent; border: none; }
QFrame#messageGroup { background: transparent; border: none; }
QFrame#thinkingPanel { background: $surface; border: 1px solid $border; border-radius: 8px; }
QFrame#codeBlock { background: $code_bg; border: 1px solid $code_border; border-radius: 9px; }
QFrame#eventCard { background: $surface; border: 1px solid $border; border-radius: 9px; }
QFrame#turnSummary { background: transparent; border: none; border-top: 1px solid $border; border-radius: 0; }
QFrame#composerShell { background: $surface_alt; border: 1px solid $border; border-radius: 16px; }
QFrame#queueRunway { background: $surface_alt; border: 1px solid $border; border-radius: 18px; }
QFrame#queueRunway[expanded="false"] { border-radius: 16px; }
QLabel#queueOverline { color: $text_faint; font-size: 10px; font-weight: 600; letter-spacing: 1.4px; }
QLabel#queueCount { background: $surface; color: $text_muted; border: 1px solid $border; border-radius: 7px; padding: 1px 6px; font-size: 10px; font-weight: 600; }
QLabel#queuePreview { color: $text_muted; font-size: 12px; }
QLabel#queueState { color: $text_faint; font-size: 11px; }
QPushButton#queueRun { background: $accent; color: $accent_text; border: 1px solid $accent; border-radius: 11px; padding: 0 12px; font-size: 11px; font-weight: 600; }
QPushButton#queueRun:hover { background: $accent_hover; border-color: $accent_hover; }
QPushButton#queueRun:pressed { background: $accent_pressed; border-color: $accent_pressed; }
QPushButton#queueToggle { background: transparent; border: 1px solid transparent; border-radius: 8px; padding: 0; }
QPushButton#queueToggle:hover { background: $surface; border-color: $border; }
QFrame#queueDivider, QFrame#queueSectionDivider { background: $border; border: none; }
QScrollArea#queueScroll, QScrollArea#queueScroll QWidget#qt_scrollarea_viewport { background: transparent; border: none; }
QWidget#queueRows { background: transparent; }
QFrame#queueRow { background: transparent; border: 1px solid transparent; border-radius: 8px; }
QFrame#queueRow:hover { background: $surface; border-color: transparent; }
QFrame#queueRow:focus { background: $surface; border-color: $accent_alt; }
QFrame#queueRow[dropTarget="true"] { background: $surface; border-color: $accent_alt; }
QLabel#queueIndex { color: $text_faint; font-family: "$mono_font"; font-size: 10px; }
QLabel#queueText { color: $text; font-size: 12px; }
QLabel#queueMeta { color: $text_faint; font-size: 10px; }
QLabel#queueSection { color: $text_disabled; font-size: 9px; font-weight: 700; letter-spacing: 1.4px; padding: 2px 0 1px 4px; }
QPushButton#queueRowAction { background: transparent; border: 1px solid transparent; border-radius: 8px; padding: 0; }
QPushButton#queueRowAction:hover { background: $surface_raised; border-color: $border; }
QPushButton#queueRowAction:pressed { background: $surface_hover; }
QWidget#composerContextRow { background: transparent; border: none; }
QFrame#composerShell QComboBox#chatSelector { background: transparent; border: 1px solid transparent; border-radius: 7px; padding: 3px 10px 3px 6px; font-size: 12px; color: $text_muted; min-height: 24px; }
QFrame#composerShell QComboBox#chatSelector[composerContextRole="model"] { color: $text; }
QFrame#composerShell QComboBox#chatSelector[composerContextRole="project"] { color: $text_muted; }
QFrame#composerShell QComboBox#chatSelector:hover { background: $surface_hover; border-color: $border; color: $text; }
QFrame#emptyState { background: transparent; border: none; }
QLabel#badge { background: $surface_alt; color: $text_muted; border: 1px solid $border; border-radius: 5px; padding: 3px 7px; font-size: 10px; }
QLabel#badge[status="ok"] { background: $success_bg; color: $success; border-color: $success_border; }
QLabel#badge[status="warn"] { background: $warning_bg; color: $warning; border-color: $warning_border; }
QLabel#badge[status="danger"] { background: $danger_bg; color: $danger; border-color: $danger_border; }
QLabel#badge[status="accent"] { background: $surface_raised; color: $text; border-color: $border_strong; }
QPlainTextEdit#composer { background: transparent; border: none; padding: 0 2px 7px 2px; font-size: 15px; }
QPlainTextEdit#thinkingEditor { background: $surface; color: $text_muted; border: 1px solid $border; border-radius: 8px; padding: 12px; font-family: "$mono_font"; font-size: 12px; }
QPlainTextEdit#monoEditor, QPlainTextEdit#agentStateEditor, QPlainTextEdit#inspectSystemPrompt, QPlainTextEdit#inspectToolDefinitions, QPlainTextEdit#inspectRequestDetails, QPlainTextEdit#inspectorOutputView { background: $code_bg; color: $text; border: 1px solid $code_border; border-radius: 8px; padding: 14px; font-family: "$mono_font"; font-size: 12px; }
QPlainTextEdit#promptEditor { background: $surface; border: 1px solid $border; border-radius: 8px; padding: 14px; font-size: 13px; }
QListWidget { background: transparent; border: none; outline: none; padding: 0; }
QListWidget::item { padding: 9px 10px; margin: 2px 0; border-radius: 7px; }
QListWidget::item:hover { background: $surface_alt; }
QListWidget::item:selected { background: $surface_raised; color: $text; }
QListWidget#providerList::item, QListWidget#settingsList::item { padding: 9px 10px; margin: 0; border-bottom: 1px solid $border; border-radius: 0; }
QListWidget#providerList::item:hover, QListWidget#settingsList::item:hover { background: $surface_alt; }
QListWidget#providerList::item:selected, QListWidget#settingsList::item:selected { background: $selection; color: $text; }
QListWidget#recentChats::item, QListWidget#historyList::item, QListWidget#dashboardChats::item { padding: 0; margin: 0; background: transparent; }
QFrame#dashboardHistoryCard { background: $surface; border: 1px solid $border; border-radius: 10px; }
QFrame#dashboardHistoryCard:hover { background: $surface_hover; border-color: $border_strong; }
QFrame#dashboardFeatureCard { background: $surface; border: 1px solid $border_strong; border-radius: 14px; }
QFrame#dashboardFeatureCard:hover { background: $surface_hover; border-color: $border_strong; }
QLabel#dashboardFeatureOverline { color: $accent; font-size: 9px; font-weight: 700; letter-spacing: 1.6px; }
QLabel#dashboardFeatureTitle { color: $text; font-size: 19px; font-weight: 600; letter-spacing: -0.3px; }
QLabel#dashboardFeaturePreview { color: $text_muted; font-size: 12px; }
QLabel#dashboardFeatureMeta { color: $text_faint; font-size: 10px; }
QFrame#dashboardHistoryRow { background: transparent; border: none; border-bottom: 1px solid $border; border-radius: 0; }
QFrame#dashboardHistoryRow:hover { background: $surface_hover; }
QLabel#dashboardRowTitle { color: $text; font-size: 13px; font-weight: 600; }
QLabel#dashboardRowPreview { color: $text_muted; font-size: 12px; }
QLabel#dashboardMeta { color: $text_faint; font-size: 10px; }
QLabel#dashboardTime { color: $text_faint; font-size: 10px; }
QLabel#dashboardStatus { color: $text_faint; background: transparent; border: 1px solid transparent; border-radius: 8px; padding: 1px 6px; font-size: 9px; font-weight: 600; letter-spacing: 0.2px; }
QLabel#dashboardStatus[state="active"] { color: $accent; background: $surface_raised; border-color: $border; }
QLabel#dashboardStatus[state="attention"] { color: $warning; background: $warning_bg; border-color: $warning_border; }

QLabel#dashboardHeroTitle { font-size: 30px; font-weight: 500; letter-spacing: -1.2px; }
QFrame#dashboardToolbar {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 $hero_start, stop:0.58 $hero_end, stop:1 $hero_glow);
    border: 1px solid $border; border-radius: 12px;
}
QFrame#dashboardToolbar QLabel#dashboardEyebrow,
QFrame#dashboardToolbar QLabel#welcomeMeta { color: $text_muted; }
QLabel#dashboardEyebrow { color: $text_faint; font-size: 9px; font-weight: 700; letter-spacing: 1.5px; }
QFrame#dashboardSection { background: transparent; border: none; }
QWidget#dashboardLiveCards { background: transparent; }
QFrame#dashboardAgents { background: transparent; border: none; }
QFrame#dashboardAgentCard { background: $surface; border: 1px solid $border; border-radius: 10px; }
QFrame#dashboardAgentCard:hover { background: $surface_hover; border-color: $border_strong; }
QLabel#dashboardAgentName { color: $text; font-size: 13px; font-weight: 600; }
QLabel#dashboardAgentMeta { color: $text_faint; font-size: 10px; }
QLabel#dashboardLiveTitle { font-size: 17px; font-weight: 600; letter-spacing: -0.3px; }
QLabel#activitySubtitle { color: $text_faint; font-size: 11px; }
QLabel#dashboardAttentionHeading { color: $text_faint; font-size: 9px; font-weight: 700; letter-spacing: 1.4px; }
QFrame#dashboardAttentionCard { background: $surface; border: 1px solid $warning_border; border-radius: 10px; }
QFrame#dashboardAttentionCard[severity="critical"] { border-color: $warning; }
QFrame#dashboardAttentionCard:hover { background: $surface_hover; border-color: $warning; }
QLabel#dashboardAttentionTitle { color: $text; font-size: 12px; font-weight: 600; }
QLabel#dashboardAttentionDetail { color: $text_faint; font-size: 10px; }
QFrame#activeConversation { background: $surface; border: 1px solid $border; border-radius: 12px; }
QFrame#activeConversation:hover { background: $surface_hover; border-color: $border_strong; }
QFrame#activeConversation[state="attention"] { border-color: $warning_border; }
QFrame#activeConversation[state="attention"]:hover { border-color: $warning; }
QFrame#activeConversation[state="running"] { border-color: $accent; }
QLabel#activeConversationTitle { color: $text; font-size: 14px; font-weight: 600; }
QLabel#activeConversationState { color: $text_muted; background: $surface_raised; border: 1px solid $border; border-radius: 8px; padding: 1px 7px; font-size: 9px; font-weight: 600; letter-spacing: 0.2px; }
QLabel#activeConversationState[state="running"] { color: $accent; }
QLabel#activeConversationState[state="attention"] { color: $warning; background: $warning_bg; border-color: $warning_border; }
QLabel#activeConversationState[state="queued"] { color: $text_faint; }
QLabel#activeConversationMeta { color: $text_faint; font-size: 10px; }
QLabel#activeConversationActivity { color: $text_muted; font-size: 12px; }
QLabel#activeConversationSubagent { color: $text_faint; font-size: 10px; }
QLabel#activeConversationQueue { color: $text_muted; background: $surface_raised; border: 1px solid $border; border-radius: 7px; padding: 1px 6px; font-size: 9px; font-weight: 600; }
QLabel#activeConversationContextText { color: $text_faint; font-size: 10px; }
QFrame#activeConversation QPushButton#quiet {
    background: $surface_alt; color: $text_muted; border: 1px solid $border;
    border-radius: 10px; padding: 3px 9px;
}
QFrame#activeConversation QPushButton#quiet:hover {
    background: $surface_hover; color: $text; border-color: $border_strong;
}
QFrame#activeConversation QPushButton#quiet:pressed {
    background: $surface_raised;
}
QFrame#activeConversation QPushButton#quiet:disabled {
    color: $text_disabled; background: transparent; border-color: $border;
}
QFrame#activeConversation QPushButton#quiet[active="true"] {
    background: $accent_soft; color: $accent; border-color: $accent_alt;
}
QFrame#activeConversation QPushButton#quiet[active="true"]:hover {
    background: $accent_soft_hover; color: $accent; border-color: $accent;
}
QLabel#speechFieldLabel, QLabel#settingsFieldLabel { color: $text_muted; font-size: 12px; }
QFrame#speechDownloadPanel { background: transparent; border: none; border-radius: 0; }
QLabel#speechDownloadTitle { color: $text; font-size: 12px; font-weight: 600; }
QLabel#speechDownloadPercent { color: $text_faint; font-size: 10px; min-width: 24px; }
QPushButton#speechCancelButton { background: transparent; color: $text_muted; border: none; border-radius: 6px; padding: 4px 8px; font-size: 11px; font-weight: 500; }
QPushButton#speechCancelButton:hover { color: $text; background: $surface_alt; border: none; }
QPushButton#speechCancelButton:disabled { color: $text_disabled; background: transparent; border: none; }
QProgressBar#speechPrepareProgress, QProgressBar#liveContextMeter { background: $surface_raised; border: none; border-radius: 2px; min-height: 4px; max-height: 4px; }
QProgressBar#speechPrepareProgress::chunk { background: $accent_alt; border-radius: 2px; }
QProgressBar#liveContextMeter::chunk { background: $accent; border-radius: 2px; }
QProgressBar#speechPrepareProgress[level="warn"]::chunk, QProgressBar#liveContextMeter[level="warn"]::chunk { background: $warning; }
QProgressBar#speechPrepareProgress[level="danger"]::chunk, QProgressBar#liveContextMeter[level="danger"]::chunk { background: $danger; }
QProgressBar#activeConversationContextMeter { background: $surface_raised; border: none; border-radius: 2px; min-height: 3px; max-height: 3px; }
QProgressBar#activeConversationContextMeter::chunk { background: $accent; border-radius: 2px; }
QProgressBar#activeConversationContextMeter[level="warn"]::chunk { background: $warning; }
QProgressBar#activeConversationContextMeter[level="danger"]::chunk { background: $danger; }
QLabel#dashboardLiveEmpty { color: $text_faint; font-size: 11px; padding: 10px 2px; }
QLabel#activeConversationDeliveryHint { color: $text_faint; font-size: 10px; }
QPlainTextEdit#activeConversationComposer { background: $surface_alt; border: 1px solid $border; border-radius: 8px; padding: 6px 8px; font-size: 12px; }
QFrame#activityPanel { background: $surface; border: 1px solid $border; border-radius: 12px; }
QFrame#activityRow { background: transparent; border: none; border-radius: 6px; }
QFrame#activityRow:hover { background: $surface_alt; }
QFrame#activityRow[unread="true"] { background: $surface_alt; }
QFrame#activityRow[unread="true"]:hover { background: $surface_hover; }
QLabel#activityUnreadMark { background: $accent; border: none; border-radius: 3px; }
QLabel#activityTitle { color: $text; font-size: 12px; font-weight: 600; }
QLabel#activityMeta { color: $text_faint; font-size: 11px; }
QLabel#activityTime { color: $text_faint; font-size: 9px; }
QLabel#historyTitle { color: $text; font-size: 14px; font-weight: 600; }
QListWidget#historyList { background: transparent; border: none; padding: 0; }
QTabWidget::pane { background: $surface; border: 1px solid $border; border-radius: 10px; }
QTabWidget#navTabs::pane, QTabWidget#providerTabs::pane, QTabWidget#providerPerformanceTabs::pane { background: transparent; border: none; }
QLabel#diagnosticsValue { color: $text; font-size: 12px; }
QLabel#diagnosticsValue[state="warn"] { color: $warning; }
QTreeWidget#diagnosticsEvents { background: $surface; border: 1px solid $border; border-radius: 10px; padding: 4px; }
QTreeWidget#diagnosticsEvents::item { padding: 5px 4px; border-bottom: 1px solid $border; }
QTreeWidget#diagnosticsEvents::item:hover { background: $surface_alt; }
QTreeWidget#diagnosticsEvents::item:selected { background: $selection; color: $text; }
QTreeWidget#diagnosticsEvents QHeaderView::section { background: transparent; color: $text_faint; border: none; border-bottom: 1px solid $border; padding: 5px 4px; font-size: 10px; }
QPlainTextEdit#diagnosticsDetail { background: $code_bg; color: $text; border: 1px solid $code_border; border-radius: 8px; padding: 8px 10px; font-family: "$mono_font"; font-size: 11px; }
QDialog#inspectorDialog, QDialog#inspectorWindow { background: $canvas; }
QTabWidget#inspectorTabs::pane, QTabWidget#inspectRequestInputs::pane, QTabWidget#inspectorDetailTabs::pane { background: transparent; border: none; }
QLabel#inspectorTitle { font-size: 17px; font-weight: 600; letter-spacing: -0.3px; }
QLabel#inspectorMeta { color: $text_muted; font-size: 11px; }
QLabel#inspectorMeta[live="true"] { color: $success; }
QLabel#inspectorAltitude { color: $text_muted; font-size: 12px; }
QFrame#graphDetailDrawer { background: $surface; border: none; border-left: 1px solid $border; }
QLabel#graphDetailIcon { background: $surface_raised; border: 1px solid $border; border-radius: 9px; }
QLabel#graphDetailKind { color: $text_faint; font-size: 10px; font-weight: 600; letter-spacing: 0.6px; }
QLabel#graphDetailSectionLabel { color: $text_faint; font-size: 10px; font-weight: 600; letter-spacing: 0.4px; }
QFrame#graphDetailMeta { background: $surface_alt; border: 1px solid $border; border-radius: 8px; }
QLabel#graphDetailKey { color: $text_faint; font-size: 10px; }
QLabel#graphDetailValue { color: $text_muted; font-size: 11px; }
QToolButton#graphDetailMore { background: transparent; border: 1px solid transparent; border-radius: 6px; padding: 5px; }
QToolButton#graphDetailMore:hover { background: $surface_alt; border-color: $border; }
QToolButton#graphDetailMore::menu-indicator { image: none; width: 0; }
QListWidget#graphDrawerFiles { background: transparent; border: none; outline: none; padding: 0; }
QListWidget#graphDrawerFiles::item { background: $surface_alt; color: $text_muted; border: 1px solid $border; border-radius: 6px; padding: 3px 8px; margin-right: 4px; font-size: 10px; }
QListWidget#graphDrawerFiles::item:hover { background: $surface_hover; border-color: $border_strong; color: $text; }
QListWidget#graphDrawerFiles::item:selected { background: $selection; border-color: $border_strong; color: $text; }
QListWidget#graphDrawerMembers { background: $surface_alt; border: 1px solid $border; border-radius: 8px; padding: 3px; }
QListWidget#graphDrawerMembers::item { padding: 5px 7px; margin: 1px 0; border-radius: 5px; }
QListWidget#graphDrawerMembers::item:hover { background: $surface_hover; }
QListWidget#graphDrawerMembers::item:selected { background: $surface_raised; color: $text; }
QPushButton#graphRelatedToggle { background: transparent; border: 1px solid transparent; color: $text_muted; text-align: left; padding: 3px 0; font-size: 11px; font-weight: 600; }
QPushButton#graphRelatedToggle:hover { color: $text; }
QListWidget#graphDrawerRelated { background: $surface_alt; border: 1px solid $border; border-radius: 8px; padding: 3px; }
QListWidget#graphDrawerRelated::item { padding: 4px 7px; margin: 1px 0; border-radius: 5px; }
QListWidget#graphDrawerRelated::item:hover { background: $surface_hover; }
QListWidget#graphDrawerRelated::item:selected { background: $surface_raised; color: $text; }
QLabel#inspectorPin { background: $surface_alt; border: 1px solid $border; border-radius: 9px; padding: 2px 8px; color: $text_muted; font-size: 10px; font-weight: 600; }
QFrame#inspectorSummaryCard, QFrame#inspectorContextCard { background: transparent; border: none; border-bottom: 1px solid $border; border-right: 1px solid $border; border-radius: 0; }
QFrame#inspectorSummaryCard[last="true"], QFrame#inspectorContextCard[last="true"] { border-right: none; }
QFrame#inspectorSummaryCard:hover { background: $surface_hover; }
QLabel#inspectorSummaryValue { font-size: 21px; font-weight: 600; letter-spacing: -0.5px; }
QLabel#inspectorSummaryLabel { color: $text_muted; font-size: 10px; font-weight: 500; }
QLabel#inspectorSummaryHint { color: $text_faint; font-size: 9px; }
QFrame#inspectorDetail { background: $surface; border: 1px solid $border; border-radius: 10px; }
QLabel#inspectorDetailTitle { font-size: 13px; font-weight: 600; }
QTreeWidget#inspectorActivityTree { background: $surface; border: 1px solid $border; border-radius: 10px; padding: 4px; }
QTreeWidget#inspectorActivityTree::item { padding: 5px 4px; border-bottom: 1px solid $border; }
QTreeWidget#inspectorActivityTree::item:hover { background: $surface_alt; }
QTreeWidget#inspectorActivityTree::item:selected { background: $selection; color: $text; }
QTreeWidget#inspectorActivityTree QHeaderView::section { background: transparent; color: $text_faint; border: none; border-bottom: 1px solid $border; padding: 5px 4px; font-size: 10px; }
QDialog#inspectorSearchDialog { background: $canvas; }
QTreeWidget#inspectorSearchResults { background: $surface; border: 1px solid $border; border-radius: 10px; padding: 4px; }
QTreeWidget#inspectorSearchResults::item { padding: 6px 4px; border-bottom: 1px solid $border; }
QTreeWidget#inspectorSearchResults::item:hover { background: $surface_alt; }
QTreeWidget#inspectorSearchResults::item:selected { background: $selection; color: $text; }
QTreeWidget#inspectorSearchResults QHeaderView::section { background: transparent; color: $text_faint; border: none; border-bottom: 1px solid $border; padding: 5px 4px; font-size: 10px; }
QTreeWidget#inspectorTimingTree { background: $surface; border: 1px solid $border; border-radius: 10px; padding: 4px; }
QTreeWidget#inspectorTimingTree::item { padding: 5px 4px; border-bottom: 1px solid $border; }
QTreeWidget#inspectorTimingTree::item:hover { background: $surface_alt; }
QTreeWidget#inspectorTimingTree::item:selected { background: $selection; color: $text; }
QTreeWidget#inspectorTimingTree QHeaderView::section { background: transparent; color: $text_faint; border: none; border-bottom: 1px solid $border; padding: 5px 4px; font-size: 10px; }
QTreeWidget#inspectorSubagentTree { background: $surface; border: 1px solid $border; border-radius: 10px; padding: 4px; }
QTreeWidget#inspectorSubagentTree::item { padding: 5px 4px; border-bottom: 1px solid $border; }
QTreeWidget#inspectorSubagentTree::item:hover { background: $surface_alt; }
QTreeWidget#inspectorSubagentTree::item:selected { background: $selection; color: $text; }
QTreeWidget#inspectorSubagentTree QHeaderView::section { background: transparent; color: $text_faint; border: none; border-bottom: 1px solid $border; padding: 5px 4px; font-size: 10px; }
QTreeWidget#inspectorContextTree { background: $surface; border: 1px solid $border; border-radius: 10px; padding: 4px; }
QTreeWidget#inspectorContextTree::item { padding: 5px 4px; border-bottom: 1px solid $border; }
QTreeWidget#inspectorContextTree::item:hover { background: $surface_alt; }
QTreeWidget#inspectorContextTree::item:selected { background: $selection; color: $text; }
QTreeWidget#inspectorContextTree QHeaderView::section { background: transparent; color: $text_faint; border: none; border-bottom: 1px solid $border; padding: 5px 4px; font-size: 10px; }
QProgressBar#inspectorContextMeter { background: $surface_raised; border: none; border-radius: 3px; min-height: 5px; max-height: 5px; }
QProgressBar#inspectorContextMeter::chunk { background: $accent; border-radius: 3px; }
QProgressBar#inspectorContextMeter[level="warn"]::chunk { background: $warning; }
QProgressBar#inspectorContextMeter[level="danger"]::chunk { background: $danger; }
QListWidget#inspectorFileList { background: $surface; border: 1px solid $border; border-radius: 10px; padding: 4px; }
QListWidget#inspectorFileList::item { padding: 7px 6px; border-bottom: 1px solid $border; }
QListWidget#inspectorFileList::item:selected { background: $selection; color: $text; }
QWidget#shellJournal { background: transparent; }
QLabel#shellTurnHeader { color: $text_faint; font-size: 10px; font-weight: 600; letter-spacing: 1.1px; padding: 10px 2px 2px 2px; }
QFrame#shellCommandBlock { background: $surface; border: 1px solid $border; border-radius: 10px; }
QFrame#shellCommandBlock:hover { border-color: $border_strong; }
QFrame#shellCommandBlock[selected="true"] { border-color: $accent; }
QFrame#shellCommandBlock[state="failed"] { border-color: $danger_border; }
QFrame#shellCommandBlock[state="running"] { border-color: $info_border; }
QLabel#shellCwd { color: $text_faint; font-family: "$mono_font"; font-size: 10px; }
QLabel#shellCommandText { color: $text; font-family: "$mono_font"; font-size: 12px; }
QLabel#shellPrompt { color: $accent_alt; font-family: "$mono_font"; font-size: 12px; font-weight: 700; }
QLabel#shellMeta { color: $text_faint; font-size: 10px; }
QLabel#shellExit { color: $text_muted; font-family: "$mono_font"; font-size: 10px; border: 1px solid $border; border-radius: 5px; padding: 0 5px; }
QLabel#shellExit[state="success"] { color: $success; border-color: $success_border; }
QLabel#shellExit[state="failed"] { color: $danger; border-color: $danger_border; }
QLabel#shellExit[state="running"] { color: $info; border-color: $info_border; }
QFrame#shellOutput { background: $code_bg; border: 1px solid $code_border; border-radius: 8px; }
QLabel#shellOutputPreview { color: $terminal_text; font-family: "$mono_font"; font-size: 11px; }
QLabel#shellOutputPreview[muted="true"] { color: $text_faint; }
QLabel#shellOutputNote { color: $warning; font-size: 10px; }
QTextBrowser#shellOutputView { background: transparent; border: none; color: $terminal_text; font-family: "$mono_font"; font-size: 11px; }
QLabel#shellEmptyTitle { color: $text; font-size: 14px; font-weight: 600; }
QLabel#shellEmpty { color: $text_muted; font-size: 12px; }
QDialog#fileViewerWindow { background: $canvas; }
QTabWidget#fileViewerTabs::pane { background: transparent; border: none; }
QLabel#fileViewerTitle { font-size: 17px; font-weight: 600; letter-spacing: -0.3px; }
QLabel#fileViewerPath { font-size: 13px; font-weight: 600; }
QLabel#fileViewerMeta, QLabel#fileViewerRevision, QLabel#fileViewerStatus { color: $text_muted; font-size: 11px; }
QLabel#fileViewerNotice { color: $text_muted; font-size: 12px; }
QPlainTextEdit#fileViewerText { background: $code_bg; color: $text; border: 1px solid $code_border; border-radius: 8px; padding: 8px; font-family: "$mono_font"; font-size: 12px; }
QListWidget#fileViewerRevisionList { background: $surface; border: 1px solid $border; border-radius: 10px; padding: 4px; }
QListWidget#fileViewerRevisionList::item { padding: 7px 6px; border-bottom: 1px solid $border; }
QListWidget#fileViewerRevisionList::item:hover { background: $surface_alt; }
QListWidget#fileViewerRevisionList::item:selected { background: $selection; color: $text; }
QLineEdit#fileViewerFind { background: $surface; color: $text; border: 1px solid $border; border-radius: 6px; padding: 4px 8px; }
QLabel#fileViewerFindStatus { color: $text_muted; font-size: 11px; }
QPushButton#findOption { background: transparent; border: 1px solid transparent; color: $text_muted; border-radius: 5px; padding: 3px 6px; font-size: 11px; font-weight: 600; }
QPushButton#findOption:hover { color: $text; background: $surface_alt; }
QPushButton#findOption:checked { color: $text; border-color: $border; background: $surface_raised; }
QTabBar::tab { background: transparent; color: $text_muted; border: none; border-bottom: 2px solid transparent; padding: 10px 16px; }
QTabBar::tab:selected { color: $text; border-bottom-color: $accent; }
QTabBar::tab:hover { color: $text; background: $surface_alt; }
QMenu { color: $text; background: $overlay; border: 1px solid $border_strong; border-radius: 0; padding: 4px; }
QMenu::item { color: $text; padding: 8px 28px 8px 10px; border-radius: 4px; font-size: 12px; }
QMenu::item:selected { color: $text; background: $surface_raised; }
QMenu::item:disabled { color: $text_disabled; }
QMenu::separator { height: 1px; background: $border; margin: 5px 8px; }
QToolTip { background: $overlay; color: $text; border: 1px solid $border_strong; padding: 8px 10px; border-radius: 6px; }
QMessageBox { background: $sidebar; }
QMessageBox QLabel { color: $text; }
QMessageBox QLabel#qt_msgbox_label { font-size: 13px; }
QMessageBox QLabel#qt_msgbox_informativelabel { color: $text_muted; font-size: 12px; }
QMessageBox QCheckBox { color: $text_muted; }
QMessageBox QDialogButtonBox QPushButton { min-width: 76px; }
QMessageBox QPushButton#danger { padding: 9px 16px; border-radius: 8px; font-weight: 600; }
QMessageBox QPushButton#quiet { padding: 9px 12px; }
QScrollArea, QScrollArea > QWidget, QScrollArea > QWidget > QWidget { background: transparent; border: none; }
QScrollBar:vertical { background: transparent; width: 7px; margin: 3px 0; }
QScrollBar::handle:vertical { background: $border_strong; min-height: 36px; border-radius: 3px; }
QScrollBar::handle:vertical:hover { background: $text_faint; }
QScrollBar:horizontal { background: transparent; height: 7px; margin: 0 3px; }
QScrollBar::handle:horizontal { background: $border_strong; min-width: 36px; border-radius: 3px; }
QScrollBar::handle:horizontal:hover { background: $text_faint; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
/* Recents rows are full-bleed capsules, so their scrollbar floats in a
   transparent gutter. The inset thumb no longer butts against the row edge or
   the sidebar edge when the list is long enough to scroll. */
QScrollBar#recentChatsScrollBar:vertical {
    background: transparent;
    width: 10px;
    margin: 4px 3px;
}
QScrollBar#recentChatsScrollBar::handle:vertical {
    background: $border_strong;
    min-height: 32px;
    border-radius: 2px;
}
QScrollBar#recentChatsScrollBar::handle:vertical:hover { background: $text_faint; }
QScrollBar#recentChatsScrollBar::add-line:vertical,
QScrollBar#recentChatsScrollBar::sub-line:vertical { width: 0; height: 0; }
QScrollBar#recentChatsScrollBar::add-page:vertical,
QScrollBar#recentChatsScrollBar::sub-page:vertical { background: transparent; }
QSlider::groove:horizontal { height: 4px; background: $border_strong; border-radius: 2px; }
QSlider::handle:horizontal { width: 14px; margin: -5px 0; background: $accent; border: 2px solid $surface; border-radius: 7px; }
QCheckBox { spacing: 8px; color: $text_muted; font-size: 12px; }
QCheckBox#featureToggleTitle { color: $text; font-size: 12px; font-weight: 500; }
QCheckBox:disabled { color: $text_disabled; }
QLabel#muted:disabled { color: $text_disabled; }
QCheckBox::indicator { width: 15px; height: 15px; }
QProgressBar#contextMeter { background: $surface_raised; border: none; border-radius: 3px; min-height: 5px; max-height: 5px; }
QProgressBar#contextMeter::chunk { background: $accent; border-radius: 3px; }
QProgressBar#contextMeter[level="warn"]::chunk { background: $warning; }
QProgressBar#contextMeter[level="danger"]::chunk { background: $danger; }
QLabel#liveContextText { color: $text_faint; font-size: 10px; min-width: 24px; }
QLabel#dashboardContextText { color: $text_faint; font-size: 10px; }
QProgressBar#dashboardContextMeter { background: $surface_raised; border: none; border-radius: 2px; min-height: 4px; max-height: 4px; }
QProgressBar#dashboardContextMeter::chunk { background: $accent; border-radius: 2px; }
QProgressBar#dashboardContextMeter[level="warn"]::chunk { background: $warning; }
QProgressBar#dashboardContextMeter[level="danger"]::chunk { background: $danger; }
QProgressBar#usageMeter { background: $surface_raised; border: none; border-radius: 3px; min-height: 7px; max-height: 7px; }
QProgressBar#usageMeter::chunk { background: $accent_alt; border-radius: 3px; }
QProgressBar#usageMeter[level="warn"]::chunk { background: $warning; }
QProgressBar#usageMeter[level="danger"]::chunk { background: $danger; }
QStatusBar { background: $sidebar; color: $text_faint; border: none; min-height: 24px; font-size: 10px; }
QStatusBar::item { border: none; }
QStatusBar QLabel { color: $text_faint; font-size: 10px; padding: 0 7px; }
QStatusBar QLabel#statusActivity { color: $text; }
QFrame#toast { background: $overlay; border: 1px solid $border_strong; border-radius: 10px; }
QLabel#toastText { color: $text; font-size: 12px; }
QPushButton#toastAction { background: transparent; border: none; color: $accent; padding: 6px 9px; font-weight: 600; }
QPushButton#toastAction:hover { background: $surface_raised; }
QFrame#subagentToolCard { background: $surface; border: 1px solid $border; border-radius: 9px; }
QWidget#subagentOverlay { background: transparent; }
QFrame#writtenFilesPanel { background: transparent; border: none; }

/* Shared chat side-rail shell, headers, rows, and collapsed pills. */
QFrame#sideRail { background: $overlay; border: 1px solid $border_strong; border-radius: 12px; }
QWidget#sideRailHeader { background: transparent; }
QLabel#sideRailTitle { color: $text_faint; font-size: 10px; font-weight: 600; }
QLabel#sideRailCount { color: $text_muted; background: $surface_raised; border: 1px solid $border; border-radius: 8px; padding: 1px 5px; font-size: 9px; font-weight: 600; }
QLabel#sideRailSummary { color: $text_faint; font-size: 9px; }
QFrame#writtenFileCard, QFrame#subagentCard { background: transparent; border: none; border-bottom: 1px solid $border; border-radius: 7px; }
QFrame#writtenFileCard:hover, QFrame#subagentCard:hover { background: $surface_alt; }
QFrame#writtenFileCard[active="true"], QFrame#subagentCard[active="true"] { background: $surface_raised; }
QFrame#subagentCard[active="true"] { border-bottom-color: transparent; border-bottom-left-radius: 0; border-bottom-right-radius: 0; }
QScrollArea#sideRailScroll { background: transparent; border: none; }
QScrollArea#sideRailScroll > QWidget > QWidget { background: transparent; }
QWidget#writtenFilesRows { background: transparent; }
QScrollBar#sideRailScrollBar:vertical { background: transparent; width: 5px; margin: 2px 0; }
QScrollBar#sideRailScrollBar::handle:vertical { background: $border_strong; min-height: 28px; border-radius: 2px; }
QScrollBar#sideRailScrollBar::handle:vertical:hover { background: $text_faint; }
QScrollBar#sideRailScrollBar::add-line, QScrollBar#sideRailScrollBar::sub-line { width: 0; height: 0; }
QScrollBar#sideRailScrollBar::add-page, QScrollBar#sideRailScrollBar::sub-page { background: transparent; }
QLabel#writtenFilesEmpty { color: $text_muted; font-size: 11px; padding: 14px 8px; }
QLabel#writtenFilesMore { color: $text_faint; font-size: 10px; padding: 8px 7px 3px; }
QLabel#writtenFileTitle, QLabel#subagentTitle { color: $text; font-size: 12px; font-weight: 600; }
QLabel#writtenFilePath { color: $text_faint; font-family: "$mono_font"; font-size: 10px; }
QLabel#writtenFileOperation { color: $accent; background: $surface_raised; border: 1px solid $border; border-radius: 6px; padding: 1px 5px; font-size: 9px; font-weight: 600; }
QLabel#writtenFileOperation[tone="created"] { color: $success; background: $success_bg; border-color: $success_border; }
QLabel#writtenFileOperation[tone="deleted"] { color: $danger; background: $danger_bg; border-color: $danger_border; }
QLabel#writtenFileAdditions { color: $success; font-family: "$mono_font"; font-size: 9px; }
QLabel#writtenFileDeletions { color: $danger; font-family: "$mono_font"; font-size: 9px; }
QLabel#writtenFileTime { color: $text_faint; font-family: "$mono_font"; font-size: 9px; }
QLabel#writtenFilesAdditions { color: $success; font-family: "$mono_font"; font-size: 9px; }
QLabel#writtenFilesDeletions { color: $danger; font-family: "$mono_font"; font-size: 9px; }
QLabel#subagentMeta { color: $text_faint; font-size: 9px; }
QLabel#subagentStatusChip { color: $text_muted; background: $surface_raised; border: 1px solid $border; border-radius: 6px; padding: 1px 5px; font-size: 9px; font-weight: 600; }
QLabel#subagentStatusChip[tone="running"] { color: $info; background: $info_bg; border-color: $info_border; }
QLabel#subagentStatusChip[tone="waiting"] { color: $warning; background: $warning_bg; border-color: $warning_border; }
QLabel#subagentStatusChip[tone="completed"] { color: $success; background: $success_bg; border-color: $success_border; }
QLabel#subagentStatusChip[tone="danger"] { color: $danger; background: $danger_bg; border-color: $danger_border; }
QLabel#subagentUnread { color: $accent; font-size: 12px; }
QPushButton#sideRailPill { background: $overlay; color: $text; border: 1px solid $border; border-radius: 14px; padding: 0 12px; min-height: 28px; max-height: 30px; font-size: 11px; }
QPushButton#sideRailPill:hover { background: $surface_raised; }
QFrame#subagentPanel { background: $surface_alt; border: 1px solid $border; border-top: none; border-radius: 0 0 10px 10px; }
QFrame#subagentToast { background: $overlay; border: 1px solid $border; border-radius: 10px; }
QLabel#subagentToastText { color: $text; font-size: 12px; }
QSplitter::handle { background: transparent; }
QSplitter::handle:hover { background: $border_strong; }
QTextBrowser { background: transparent; border: none; }
QWidget#inspectorGraphView { background: transparent; }
""")


_CLASSIC_TEMPLATE = Template(r"""
/* Classic: the refined baseline. */
QWidget#workspaceSurface {
    border-radius: 18px;
}
QFrame#card, QFrame#panel, QFrame#settingsCard {
    border-radius: 14px;
}
QFrame#composerShell {
    border-radius: 16px;
}
QFrame#queueRunway {
    border-radius: 16px;
}
QFrame#queueRunway[expanded="false"] {
    border-radius: 16px;
}
QPushButton#queueRun {
    border-radius: 9px;
}
QPushButton#queueToggle, QPushButton#queueRowAction {
    border-radius: 7px;
}
QFrame#userMessage {
    border-radius: 16px;
}
QFrame#eventCard, QFrame#thinkingPanel, QFrame#attachmentCard,
QFrame#contextPreviewPane, QFrame#savedPromptRow,
QFrame#dashboardHistoryCard, QFrame#dashboardFeatureCard,
QFrame#dashboardAgentCard, QFrame#activeConversation,
QFrame#activityPanel, QFrame#promptCard {
    border-radius: 12px;
}
QPushButton, QComboBox, QLineEdit, QPlainTextEdit, QSpinBox, QDoubleSpinBox {
    border-radius: 8px;
}
QPushButton#primary, QPushButton#sidebarNewChat {
    border-radius: 9px;
}
QWidget#sidebar[collapsed="true"] QPushButton#sidebarNewChat {
    border-radius: 21px;
}
QPushButton#nav:checked, QPushButton#railNav:checked {
    background: $sidebar_active;
}
QPushButton#filterChip:checked, QPushButton#historyFilter:checked {
    border-radius: 7px;
}
QFrame#toast {
    border-radius: 12px;
}
QScrollBar:vertical {
    width: 8px;
}
QScrollBar:horizontal {
    height: 8px;
}
QScrollBar::handle:vertical, QScrollBar::handle:horizontal {
    border-radius: 4px;
}
""")


_LAYERED_TEMPLATE = Template(r"""
/* Layered: floating planes over an ambient canvas. */
QWidget#appShell {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 $canvas, stop:0.55 $sidebar, stop:1 $surface_alt);
}
QWidget#sidebar {
    background: $overlay;
    border: 1px solid $border;
    border-radius: 20px;
}
QWidget#workspaceSurface {
    background: $surface;
    border-radius: 24px;
    border: 1px solid $border_strong;
}
QFrame#topbar {
    background: transparent;
    border: none;
    border-bottom: 1px solid $border;
}
QFrame#card, QFrame#panel, QFrame#settingsCard,
QFrame#dashboardFeatureCard, QFrame#dashboardHistoryCard,
QFrame#dashboardAgentCard, QFrame#activeConversation,
QFrame#sideRail, QFrame#activityPanel, QFrame#promptCard,
QFrame#promptForm, QFrame#attachmentCard, QFrame#contextPreviewPane,
QFrame#savedPromptRow, QFrame#eventCard, QFrame#setupCard {
    background: $surface_raised;
    border: 1px solid $border;
    border-radius: 18px;
}
QFrame#card:hover, QFrame#panel:hover, QFrame#settingsCard:hover,
QFrame#dashboardFeatureCard:hover, QFrame#dashboardHistoryCard:hover,
QFrame#dashboardAgentCard:hover, QFrame#activeConversation:hover,
QFrame#activityPanel:hover, QFrame#promptCard:hover,
QFrame#attachmentCard:hover, QFrame#savedPromptRow:hover,
QFrame#eventCard:hover, QFrame#setupCard:hover {
    background: $surface_hover;
    border-color: $border_strong;
}
/* Qt paints a rounded background as a plain square once the radius exceeds
   half of the widget's height. A running command card is header-only and
   shorter than that until its output toggle appears. Reserve the height the
   radius needs so live cards stay rounded. */
QFrame#eventCard {
    min-height: 34px;
}
QFrame#composerShell {
    background: $surface_raised;
    border: 1px solid $border;
    border-radius: 20px;
}
QFrame#queueRunway {
    background: $surface_raised;
    border-radius: 20px;
}
QFrame#queueRunway[expanded="false"] {
    border-radius: 18px;
}
QFrame#queueRow:hover, QFrame#queueRow:focus,
QFrame#queueRow[dropTarget="true"] {
    background: $surface_hover;
}
QLabel#queueCount {
    background: $surface_alt;
}
QPushButton#queueToggle:hover, QPushButton#queueRowAction:hover {
    background: $surface_hover;
}
QPushButton#queueRun {
    border-radius: 11px;
}
QFrame#userMessage {
    background: $surface_raised;
    border: 1px solid $border;
    border-radius: 18px;
}
QFrame#assistantMessage {
    background: transparent;
    border: none;
}
QFrame#thinkingPanel {
    background: $surface_raised;
    border: 1px solid $border;
    border-radius: 12px;
}
QFrame#codeBlock {
    border-radius: 12px;
}
QFrame#toast {
    background: $overlay;
    border: 1px solid $border_strong;
    border-radius: 14px;
}
QPushButton, QComboBox, QLineEdit, QPlainTextEdit, QSpinBox, QDoubleSpinBox {
    border-radius: 10px;
    padding: 7px 12px;
}
QPushButton#primary, QPushButton#sidebarNewChat {
    border-radius: 12px;
    padding: 9px 16px;
}
QWidget#sidebar[collapsed="true"] QPushButton#sidebarNewChat {
    border-radius: 20px;
}
QFrame#composerShell QPushButton#primary {
    border-radius: 11px;
}
/* The stop control sits beside the submit control, so match its corners. */
QPushButton#stopControl {
    border-radius: 11px;
}
QPushButton#dictateButton {
    border-radius: 11px;
}
QPushButton#nav, QPushButton#railNav {
    border-radius: 10px;
}
QPushButton#nav:checked, QPushButton#railNav:checked {
    background: $accent_soft;
    color: $text;
}
QPushButton#filterChip, QPushButton#historyFilter {
    border-radius: 8px;
}
QPushButton#jumpPill {
    border-radius: 16px;
}
QListWidget::item, QTreeWidget::item {
    border-radius: 8px;
}
QListWidget#historyList::item:hover {
    background: $accent_soft;
    border-radius: 10px;
}
QListWidget::item:selected, QTreeWidget::item:selected {
    background: $accent_soft;
    color: $text;
    border-radius: 10px;
}
QListWidget#providerList::item:selected, QListWidget#settingsList::item:selected {
    background: $accent_soft;
}
QMenu {
    border-radius: 12px;
}
QToolTip {
    border-radius: 10px;
}
QTabWidget::pane {
    border-radius: 14px;
}
QScrollBar:vertical {
    width: 8px;
}
QScrollBar:horizontal {
    height: 8px;
}
QScrollBar::handle:vertical, QScrollBar::handle:horizontal {
    border-radius: 4px;
}
""")


_CAPSULE_TEMPLATE = Template(r"""
/* Capsule: Layered's floating form with tighter chrome and a pill composer. */
QWidget#appShell {
    background: $canvas;
}
QWidget#sidebar {
    background: $overlay;
    border: 1px solid $border;
    border-radius: 16px;
}
QWidget#workspaceSurface {
    background: $surface;
    border: 1px solid $border_strong;
    border-radius: 18px;
}
QFrame#topbar {
    background: transparent;
    border: none;
    border-bottom: 1px solid $border;
}
QFrame#card, QFrame#panel,
QFrame#dashboardFeatureCard, QFrame#dashboardHistoryCard,
QFrame#dashboardAgentCard, QFrame#activeConversation,
QFrame#activityPanel, QFrame#promptCard, QFrame#promptForm,
QFrame#attachmentCard, QFrame#contextPreviewPane,
QFrame#savedPromptRow, QFrame#setupCard {
    background: $surface_raised;
    border: 1px solid $border;
    border-radius: 12px;
}
QFrame#card:hover, QFrame#panel:hover,
QFrame#dashboardFeatureCard:hover, QFrame#dashboardHistoryCard:hover,
QFrame#dashboardAgentCard:hover, QFrame#activeConversation:hover,
QFrame#activityPanel:hover, QFrame#promptCard:hover,
QFrame#promptForm:hover, QFrame#attachmentCard:hover,
QFrame#contextPreviewPane:hover, QFrame#savedPromptRow:hover,
QFrame#setupCard:hover {
    background: $surface_hover;
    border-color: $border_strong;
}
QFrame#settingsSection, QFrame#settingsCard {
    background: transparent;
    border: none;
    border-bottom: 1px solid $border;
    border-radius: 0;
}
QFrame#settingsCard:hover {
    background: $surface_alt;
}
QFrame#settingsSection[last="true"] {
    border-bottom: none;
}
QFrame#composerShell {
    background: $surface_raised;
    border: 1px solid $border;
    border-radius: 26px;
}
QFrame#queueRunway {
    background: $surface_raised;
    border-radius: 26px;
}
QFrame#queueRunway[expanded="false"] {
    border-radius: 17px;
}
QFrame#queueRow:hover, QFrame#queueRow:focus,
QFrame#queueRow[dropTarget="true"] {
    background: $surface_hover;
}
QLabel#queueCount {
    background: $surface_alt;
}
QPushButton#queueToggle:hover, QPushButton#queueRowAction:hover {
    background: $surface_hover;
}
QPushButton#queueRun {
    border-radius: 14px;
}
QPushButton#queueToggle, QPushButton#queueRowAction {
    border-radius: 10px;
}
QPlainTextEdit#composer {
    padding: 0 2px 2px 2px;
}
QFrame#userMessage {
    background: $surface_raised;
    border: 1px solid $border;
    border-radius: 20px;
}
QFrame#assistantMessage {
    background: transparent;
    border: none;
}
QFrame#thinkingPanel {
    background: $surface_raised;
    border: 1px solid $border;
    border-radius: 20px;
}
QPlainTextEdit#thinkingEditor {
    border-radius: 22px;
}
QFrame#eventCard {
    background: $surface_raised;
    border: 1px solid $border;
    border-radius: 16px;
}
QFrame#eventCard:hover, QFrame#thinkingPanel:hover {
    border-color: $border_strong;
}
QFrame#codeBlock {
    border-radius: 10px;
}
QFrame#toast {
    background: $overlay;
    border: 1px solid $border_strong;
    border-radius: 14px;
}
QPushButton, QComboBox, QLineEdit, QPlainTextEdit, QSpinBox, QDoubleSpinBox {
    border-radius: 10px;
    padding: 5px 10px;
}
QLineEdit {
    border-radius: 14px;
}
QPushButton#primary, QPushButton#sidebarNewChat {
    border-radius: 16px;
    padding: 7px 14px;
}
QPushButton#quiet {
    border-radius: 14px;
}
QPushButton#promptToggle {
    border-radius: 12px;
}
QFrame#composerShell QPushButton#primary {
    border-radius: 14px;
    padding: 0;
}
QPushButton#stopControl {
    border-radius: 14px;
    min-width: 28px;
    max-width: 28px;
    min-height: 28px;
    max-height: 28px;
}
QPushButton#dictateButton {
    border-radius: 14px;
}
QPushButton#nav, QPushButton#railNav {
    background: transparent;
    border: 1px solid transparent;
    border-radius: 14px;
}
QPushButton#nav:checked, QPushButton#railNav:checked {
    background: $accent_soft;
    color: $text;
}
QPushButton#filterChip, QPushButton#historyFilter {
    border-radius: 13px;
}
QListWidget::item, QTreeWidget::item {
    padding: 7px 9px;
    margin: 1px 0;
    border-radius: 7px;
}
QListWidget#historyList::item:hover {
    background: $accent_soft;
    border-radius: 8px;
}
QListWidget::item:selected, QTreeWidget::item:selected {
    background: $accent_soft;
    color: $text;
    border-radius: 7px;
}
QListWidget#providerList::item, QListWidget#settingsList::item {
    border-bottom: 1px solid $border;
    border-radius: 0;
}
QListWidget#providerList::item:selected, QListWidget#settingsList::item:selected {
    background: $accent_soft;
}
QFrame#subtlePanel, QFrame#toolbarGroup, QFrame#historyToolbar,
QFrame#providerToolbar {
    background: transparent;
    border: none;
    border-bottom: 1px solid $border;
    border-radius: 0;
}
QFrame#activeConversation[state="attention"] {
    border-color: $warning_border;
}
QFrame#activeConversation[state="running"] {
    border-color: $accent;
}
QFrame#divider, QFrame#vDivider {
    background: $border;
}
QMenu {
    border-radius: 10px;
}
QToolTip {
    border-radius: 10px;
}
QTabWidget::pane {
    border-radius: 12px;
}
QPushButton#jumpPill {
    border-radius: 22px;
}
QScrollBar:vertical {
    width: 4px;
    margin: 4px 0;
}
QScrollBar:horizontal {
    height: 4px;
    margin: 0 4px;
}
QScrollBar::handle:vertical, QScrollBar::handle:horizontal {
    border-radius: 2px;
}

/* Capsule geometry: more of Compact's controls read as soft pills. */
QWidget#sidebar {
    border-radius: 22px;
}
QWidget#workspaceSurface {
    border-radius: 22px;
}
QFrame#composerShell {
    border-radius: 32px;
}
QFrame#userMessage {
    border-radius: 22px;
}
QFrame#card, QFrame#panel, QFrame#settingsCard,
QFrame#dashboardFeatureCard, QFrame#dashboardHistoryCard,
QFrame#dashboardAgentCard, QFrame#activeConversation,
QFrame#activityPanel, QFrame#promptCard, QFrame#promptForm,
QFrame#attachmentCard, QFrame#contextPreviewPane,
QFrame#savedPromptRow, QFrame#setupCard, QFrame#toast,
QFrame#sideRail, QFrame#subagentPanel, QFrame#recentsPopup,
QFrame#savedPromptsPopup, QFrame#activityPopup,
QFrame#dashboardToolbar {
    border-radius: 18px;
}
QFrame#eventCard, QFrame#thinkingPanel {
    border-radius: 22px;
}
/* Qt falls back to square corners when a radius is larger than half the
   widget's height. Header-only live event cards are shorter than 2 x 22px,
   so reserve that height and let the capsule stay a capsule while a command
   is still running. */
QFrame#eventCard, QFrame#thinkingPanel {
    min-height: 44px;
}
/* A one-line user prompt is shorter than 2 x 22px, so the capsule would
   render with square corners. Reserve the height the radius needs. */
QFrame#userMessage {
    min-height: 44px;
}
/* Saved-prompt rows are also shorter than 2 x 18px until the stylesheet
   reserves the height their capsule radius needs. */
QFrame#savedPromptRow {
    min-height: 36px;
}
QPushButton, QComboBox, QLineEdit, QSpinBox, QDoubleSpinBox {
    border-radius: 14px;
}
QLineEdit#savedPromptEntry, QPushButton#savedPromptAdd {
    border-radius: 14px;
}
QPushButton#primary {
    border-radius: 12px;
}
QPushButton#sidebarNewChat {
    border-radius: 20px;
}
QWidget#sidebar[collapsed="true"] QPushButton#sidebarNewChat {
    border-radius: 24px;
}
QPushButton#iconButton,
QPushButton#filterChip, QPushButton#historyFilter,
QPushButton#choiceChip {
    border-radius: 12px;
}
QPushButton#statusPill, QPushButton#sidebarLink,
QPushButton#savedPromptAction, QPushButton#attachmentClear {
    border-radius: 9px;
}
QPushButton#nav, QPushButton#railNav {
    border-radius: 18px;
}
QPushButton#jumpPill, QPushButton#sideRailPill {
    border-radius: 16px;
}
QPushButton#graphTurnChip, QPushButton#findOption {
    border-radius: 10px;
}
QComboBox#chatSelector, QLineEdit#historySearch {
    border-radius: 12px;
}
QListWidget::item, QTreeWidget::item {
    border-radius: 11px;
}
/* Recents read as capsules rather than rounded rectangles. */
QWidget#recentChatRow,
QWidget#recentChatRow:hover,
QWidget#recentChatRow[active="true"],
QWidget#recentChatRow[active="true"]:hover {
    border-radius: 22px;
}
QListWidget#providerList::item, QListWidget#settingsList::item {
    border-radius: 0;
}
QTabBar::tab {
    background: transparent;
    border: 1px solid transparent;
    border-radius: 14px;
    padding: 8px 14px;
}
QTabBar::tab:selected {
    background: $accent_soft;
    border-color: $border;
    border-bottom-color: $border;
}
QTabBar::tab:hover {
    border-color: $border;
}
QMenu {
    border-radius: 14px;
}
QToolTip {
    border-radius: 12px;
}
QLabel#badge, QLabel#sessionCount, QLabel#recentsCount,
QLabel#railOverflowBadge,
QLabel#sideRailCount, QLabel#activeConversationState,
QLabel#activeConversationQueue, QLabel#dashboardStatus,
QLabel#subagentStatusChip, QLabel#inspectorPin,
QLabel#kbd, QLabel#attachmentSummaryLabel,
QLabel#writtenFileOperation, QLabel#writtenFileTime,
QLabel#writtenFilesMore {
    border-radius: 8px;
}
QFrame#writtenFileCard, QFrame#subagentCard {
    border-radius: 16px;
}
QFrame#codeBlock {
    border-radius: 14px;
}
QPlainTextEdit#monoEditor {
    border-radius: 14px;
}
QLabel#contextSummary {
    border-radius: 9px;
}
QFrame#inspectorDetail, QFrame#inspectorSearchResults,
QTreeWidget#diagnosticsEvents, QTreeWidget#inspectorActivityTree,
QTreeWidget#inspectorSearchResults, QTreeWidget#inspectorTimingTree,
QTreeWidget#inspectorSubagentTree, QTreeWidget#inspectorContextTree,
QListWidget#inspectorFileList, QListWidget#fileViewerRevisionList,
QListWidget#contextFileList, QListWidget#graphDrawerMembers,
QListWidget#graphDrawerRelated {
    border-radius: 16px;
}
""")
