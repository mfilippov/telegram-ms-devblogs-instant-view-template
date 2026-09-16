~version: "2.1"

# Release notes only; exclude documentation, navigation and the updates index.
?exists: //div[has-class("release-notes")]//main[has-class("docs-main-content")]/h1
title: //main[has-class("docs-main-content")]/h1
body: //main[has-class("docs-main-content")]

# Keep setting names, but omit the interactive menus and page controls.
@remove: //main[has-class("docs-main-content")]//button
@remove: //main[has-class("docs-main-content")]//svg
@remove: //main[has-class("docs-main-content")]//*[has-class("setting-dropdown-menu")]
@remove: //main[has-class("docs-main-content")]//*[has-class("feedback")]
@remove: //main[has-class("docs-main-content")]//*[@id="scroll-to-top"]

# The title is rendered separately from the article body.
@remove: //main[has-class("docs-main-content")]/h1

# Markdown images and videos are wrapped in paragraphs on the source page.
@split_parent: //main[has-class("docs-main-content")]//a/img
@split_parent: //main[has-class("docs-main-content")]//p/img
@split_parent: //main[has-class("docs-main-content")]//p/video
