"""Base Pygments syntax styles and tinting helper."""

from typing import ClassVar

from pygments.style import Style
from pygments.token import (
    Comment,
    Error,
    Generic,
    Keyword,
    Name,
    Number,
    Operator,
    Punctuation,
    String,
    Text,
    Whitespace,
)


class SkynetCharcoalStyle(Style):
    """Quiet, desaturated syntax colours for the charcoal theme."""

    background_color = '#292929'
    highlight_color = '#3e3e3e'
    styles: ClassVar[dict] = {
        Text: '#e0e0dc',
        Whitespace: '#e0e0dc',
        Error: '#e5a8a5',
        Comment: 'italic #96969f',
        Comment.Preproc: '#aeb2c8',
        Keyword: 'bold #c8c4e0',
        Keyword.Pseudo: 'nobold #c8c4e0',
        Keyword.Type: '#bcc7dc',
        Operator: '#a8a8b3',
        Operator.Word: 'bold #c8c4e0',
        Punctuation: '#9a9aa5',
        Name: '#e0e0dc',
        Name.Builtin: '#c1cde2',
        Name.Builtin.Pseudo: '#c1cde2',
        Name.Function: '#f0f0f4',
        Name.Class: '#ced8e8',
        Name.Decorator: '#bcc7dc',
        Name.Attribute: '#bcc7dc',
        Name.Tag: '#c8c4e0',
        Name.Constant: '#d2c9e4',
        Name.Variable: '#e0e0dc',
        String: '#aecbb7',
        String.Doc: 'italic #92aa98',
        String.Escape: '#d8bd95',
        Number: '#d8bd95',
        Generic.Deleted: '#ca938c',
        Generic.Inserted: '#94b9a0',
        Generic.Heading: 'bold #f4f4f6',
        Generic.Subheading: 'bold #dcdce6',
        Generic.Emph: 'italic #dcdce6',
        Generic.Strong: 'bold #f4f4f6',
        Generic.Prompt: '#96969f',
    }


class SkynetIvoryStyle(Style):
    """Ink-on-paper syntax colours for the ivory theme."""

    background_color = '#f7f4ec'
    highlight_color = '#ebe4d7'
    styles: ClassVar[dict] = {
        Text: '#39352e',
        Whitespace: '#39352e',
        Error: '#9c4a42',
        Comment: 'italic #79715f',
        Comment.Preproc: '#7a6748',
        Keyword: 'bold #6b5b3f',
        Keyword.Pseudo: 'nobold #6b5b3f',
        Keyword.Type: '#7a6a4b',
        Operator: '#756e62',
        Operator.Word: 'bold #6b5b3f',
        Punctuation: '#8a8377',
        Name: '#39352e',
        Name.Builtin: '#6b5b3f',
        Name.Builtin.Pseudo: '#6b5b3f',
        Name.Function: '#33302a',
        Name.Class: '#5f5138',
        Name.Decorator: '#7a6a4b',
        Name.Attribute: '#635540',
        Name.Tag: '#6b5b3f',
        Name.Constant: '#775c35',
        Name.Variable: '#39352e',
        String: '#4d694f',
        String.Doc: 'italic #67755f',
        String.Escape: '#8a5e36',
        Number: '#8a5e36',
        Generic.Deleted: '#9c4a42',
        Generic.Inserted: '#4a7157',
        Generic.Heading: 'bold #39352e',
        Generic.Subheading: 'bold #4a443a',
        Generic.Emph: 'italic #4a443a',
        Generic.Strong: 'bold #39352e',
        Generic.Prompt: '#79715f',
    }


def _tinted_syntax(base, class_name, background, highlight, overrides):
    """Derive a variant syntax style from a mode's neutral token map."""
    styles = dict(base.styles)
    styles.update(overrides)
    return type(class_name, (Style,), {
        'background_color': background,
        'highlight_color': highlight,
        'styles': styles,
    })


class SkynetNeutralDarkStyle(Style):
    """Value-only syntax colours for the neutral dark themes."""

    background_color = '#161616'
    highlight_color = '#484848'
    styles: ClassVar[dict] = {
        Text: '#e8e8e8',
        Whitespace: '#e8e8e8',
        Error: 'bold #ffffff',
        Comment: 'italic #868686',
        Comment.Preproc: '#a4a4a4',
        Keyword: 'bold #ffffff',
        Keyword.Pseudo: 'nobold #ffffff',
        Keyword.Type: '#d7d7d7',
        Operator: '#b7b7b7',
        Operator.Word: 'bold #ffffff',
        Punctuation: '#868686',
        Name: '#e8e8e8',
        Name.Builtin: '#d7d7d7',
        Name.Builtin.Pseudo: '#d7d7d7',
        Name.Function: 'bold #ffffff',
        Name.Class: '#e8e8e8',
        Name.Decorator: '#d7d7d7',
        Name.Attribute: '#c4c4c4',
        Name.Tag: '#d7d7d7',
        Name.Constant: '#c4c4c4',
        Name.Variable: '#e8e8e8',
        String: '#b7b7b7',
        String.Doc: 'italic #a4a4a4',
        String.Escape: '#d7d7d7',
        Number: '#d7d7d7',
        Generic.Deleted: 'bold #a4a4a4',
        Generic.Inserted: 'bold #e8e8e8',
        Generic.Heading: 'bold #ffffff',
        Generic.Subheading: 'bold #e8e8e8',
        Generic.Emph: 'italic #e8e8e8',
        Generic.Strong: 'bold #ffffff',
        Generic.Prompt: '#868686',
    }


class SkynetNeutralLightStyle(Style):
    """Value-only syntax colours for the neutral light themes."""

    background_color = '#ebebeb'
    highlight_color = '#d1d1d1'
    styles: ClassVar[dict] = {
        Text: '#2e2e2e',
        Whitespace: '#2e2e2e',
        Error: 'bold #121212',
        Comment: 'italic #666666',
        Comment.Preproc: '#525252',
        Keyword: 'bold #121212',
        Keyword.Pseudo: 'nobold #121212',
        Keyword.Type: '#2e2e2e',
        Operator: '#4d4d4d',
        Operator.Word: 'bold #121212',
        Punctuation: '#666666',
        Name: '#2e2e2e',
        Name.Builtin: '#333333',
        Name.Builtin.Pseudo: '#333333',
        Name.Function: 'bold #121212',
        Name.Class: '#2b2b2b',
        Name.Decorator: '#333333',
        Name.Attribute: '#3d3d3d',
        Name.Tag: '#333333',
        Name.Constant: '#3d3d3d',
        Name.Variable: '#2e2e2e',
        String: '#4d4d4d',
        String.Doc: 'italic #5d5d5d',
        String.Escape: '#333333',
        Number: '#333333',
        Generic.Deleted: 'bold #4d4d4d',
        Generic.Inserted: 'bold #2e2e2e',
        Generic.Heading: 'bold #121212',
        Generic.Subheading: 'bold #2e2e2e',
        Generic.Emph: 'italic #2e2e2e',
        Generic.Strong: 'bold #121212',
        Generic.Prompt: '#666666',
    }


