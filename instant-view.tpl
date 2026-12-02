~version: "2.1"

# Resolve the title even if the article layout differs in Telegram's HTML.
title: (//article//h1[normalize-space(.) != ""])[1]
title: (//h1[normalize-space(.) != ""])[1]
title: //meta[@property="og:title"]/@content[normalize-space(.) != ""]
title: //head/title[normalize-space(.) != ""]

?exists: //article//div[has-class("entry-content")]

author: //a[@data-bi-id="post_page_body_author_top_name"]
author: //div[has-class("post-detail-avatar-section")]//p

@remove: //div[has-class("author-header")]
@remove: //div[has-class("entry-meta")]
@remove: //div[has-class("social-icon-bar-mobile")]
@remove: //div[has-class("postdetail-author-info")]
@remove: //img[has-class("emoji")]
@remove: //footer

# Keep regular image URLs when lazy-loading attributes are absent.
@set_attr(src, @data-src): //article//img[normalize-space(@data-src) != ""]
@set_attr(srcset, @data-srcset): //article//img[normalize-space(@data-srcset) != ""]
@remove: //article//img[starts-with(@src, "data:image/") and not(normalize-space(@srcset))]

# Lift media wrappers before their contents; keep ordinary inline spans intact.
@split_parent: //article//p//span[.//img or .//video or .//iframe]
@split_parent: //article//p//video
# Keep a figure's image and caption together when lifting it out of a paragraph.
@split_parent: //article//p/figure
@split_parent: //article//a//img
# Unwrap bold images before lifting them out of the heading itself.
@split_parent: //article//h2//strong/img
@split_parent: //article//h2//img
@split_parent: //article//h3//img
@split_parent: //article//p//em//img
@split_parent: //article//p//iframe
@split_parent: //article//p//figure//a//img
@split_parent: //article//p//figure//img
@split_parent: //article//p//img

# WordPress wraps tables in <figure class="wp-block-table">; a figure may hold media only.
@split_parent: //article//figure/table
@remove: //article//figure[not(.//img or .//video or .//iframe or .//audio) and not(normalize-space(.))]

# Exclude surrounding author panels, reactions and related articles.
body: //article//div[has-class("entry-content")]
