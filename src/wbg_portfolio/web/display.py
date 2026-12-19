"""How much the pages show and in what colour: row limits, widths and the colours the pages draw with
(the house colours are the kit's, in CSS variables). Nothing a person tunes; each is named once here."""
NARROW = 576            # pixels: a window narrower than this is a phone's (look.py's CSS and script use it too)
SENTENCES_SHOWN = 3     # per project in the side panel before "show more"; all a project brings when it lists more than OPEN_UP_TO
SENTENCES_MAX = 40      # per project, opened
OPEN_UP_TO = 4          # a side panel of this many projects or fewer shows them all open
PANEL_PROJECTS = 50     # projects a side panel lists, most commitments first; the download has every one
COMING_ROWS = 40        # packages the Overview's coming-up list holds
COMING_SHOWN = 8        # of those, shown before "Show the next ..."
COMING_TEXT_CUT = 160   # characters of a package's description in the coming-up list
LIST_TEXT_CUT = 220     # ... in a project's package list
TITLE_CUT = 80          # ... in the title of a click on a package
HOVER_CUT = 90          # ... in a bubble's hover
BOARD_ROWS = 8          # cards a board column shows before "show more"
WIDE_CELL = 56          # pixels of a grid cell, and of the narrow form
NARROW_CELL = 48
NARROW_LABEL = 120      # pixels of a grid's row names on a phone
PACKAGES_SHOWN = 40     # linked packages and documents a project page lists before "show all"
DATA_CHECK_SECONDS = 300    # how often the publish and the day are looked at for a change
EXCEL_WIDTH_ROWS = 200      # rows a download's column width is judged from
EXCEL_MAX_WIDTH = 60        # characters
EXCEL_NOTES_WIDTH = (24, 120)   # the Notes sheet's first columns, and its text column
# colours
BLUE, GREEN, AMBER, GREY, LIGHT_GREY, PALE = "#2458b3", "#1f8a70", "#c77d00", "#6b7280", "#9aa1ac", "#d9dde3"
VALUE_W_PHONE_PROJECTS, VALUE_W_PHONE, VALUE_W_SPLIT, VALUE_W = 120, 72, 250, 110   # pixels a bar's count has beside it
