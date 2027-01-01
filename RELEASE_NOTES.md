# Release Notes

# CARA v2.9.7 - 3D Board and Focus Mode

**Release Date:** 01.01.2027

This release adds an optional **3D Board** and introduces **Focus Mode**. It also includes several optimizations and code refactorings. Player stats calculation now runs faster and PGN parsing has been improved.

## New Features

- **3D Board:** Switch to a three-dimensional view with **Board → 3D Board** or `Alt+D`. Drag with the left mouse button to rotate the view, use the mouse wheel or `+` / `-` to zoom. It supports the various board arrows and piece exploration trajectory visualizations. The positional heatmap, annotations layer and move quality icons remain exclusive with the 2d board view.
- **Focus Mode:** Hide the game-information header and all board widgets at once with **Board → Focus Mode** or `Alt+F`. The widgets keep their previous visibility settings, so turning Focus Mode off restores the same layout. Focus Mode works with both the 2D and 3D boards, however it works particularly well with the 3D board as it allows the board to fill the whole viewport.

## Enhancements

- **Player stats:** Calculating player stats is noticeably faster.
- **PGN database opening:** Large databases open more efficiently, this is especially noticeable when opening multiple larger PGN files at once.
- **Linux compatibility:** On a Wayland session, CARA prefers XWayland. The Linux app bundle no longer bundles the C++ runtime, so the host system can use its own version.
- **Code refactoring:** Several "under-the-hood" improvements by refactoring some modules and ensuring better alignment with the project's target code architecture.

## Documentation

- **User manual:** Updated the Manual for the 3D Board, Focus Mode, and the new shortcuts.

---

# CARA v2.9.6 - Maintenance Release

**Release Date:** 27.12.2026

This release implements optional limiting of the Evaluation bar/task search depth, with the default at 25. You can override this in the **Engine Configuration** dialog under **Evaluation** → **Max Depth**. It improves the **Engine Configuration** dialog with better hover tooltips, explaining the most important settings and recommended values for the respective task. The **Player Stats** Openings section has been improved with links to the related games and **Opening Encyclopedia** entries. Additional small improvements and bug fixes (see below).

## New Features

- **Evaluation depth limit:** On the Evaluation tab of Engine Configuration, **Max Depth** limits how far the evaluation bar searches. The default is 25. Enter 0 to let the engine keep searching without a depth limit. When the limit is reached, the status bar reports that the engine stopped at that depth.
- **Engine setting tooltips:** Hover a setting in Engine Configuration to see what it does and the value CARA recommends for the current task.
- **Player Stats openings:** Click a game count to open those games in a **Search Results** tab. When an encyclopedia entry exists, an info icon beside the opening name opens that entry.

## Enhancements

- **Horizontal evaluation bar:** On the top or bottom, White’s advantage grows rightward from the center and Black’s advantage grows leftward. The value tooltip follows the pointer. The padding on the Scholar theme has been improved.
- **Phase accuracy hover:** Hovering the phase accuracy graph follows the nearer White or Black line.
- **Status bar:** Game Analysis and Bulk Analysis take priority over the status bar reporting when the Evaluation Bar is also showing.
- **Engine defaults:** Improved UCI option defaults when adding new Engines: **Own Book** off for evaluation, so a depth-limited search still evaluates the position. **Show WDL** is turned on for Manual Analysis when the engine supports it.

## Bug Fixes

- **Evaluation bar:** Fixed a bug that resulted in unnecessary draw calls when the Evaluation bar was shown.

## Documentation

- **User manual:** Updated the Manual in accordance with this Release.

---

# CARA v2.9.5 - It's about time!

**Release Date:** 24.12.2026

This release reads encoded clock times from game PGNs and uses them on the board, in **Player Stats**, and in **Game Summary**. Separate White and Black clock widgets show remaining time and elapsed move time when available or deducible. Player Stats includes new  **Clock Habits**, **Accuracy under time pressure**, and **Accuracy over the remaining clock** sections. Game Summary adds clock figures, a **Time economy** graph, and clock details on the summary graphs and critical moments. 

Both Chess.com and Lichess do encode clock time information, so this feature works very well with the **Import Games from Online** function.

## New Features

- **Clock widgets:** When a PGN encodes `[%clk]` or `[%emt]`, CARA shows a White clock and a Black clock. Each widget can be placed and shown or hidden on its own. The clocks appear only when the game has usable clock times. With a simple `TimeControl` such as `300` or `300+3`, CARA can calculate remaining time from elapsed times, or elapsed time from the change in remaining time.
- **Player Stats clock analysis:** For analyzed games with usable clock times, Player Stats can show clock habits, accuracy under time pressure, and accuracy over the remaining clock. Overview reports how many games contributed clock times and the player’s accuracy on moves started with a critical remaining clock. Significant Moves lists blunders played with little time left.
- **Game Summary clock figures:** Key Statistics shows each side’s median move time and longest think. The longest-think move is a link. When remaining time is available, Key Statistics also shows the remaining clock at the end of the game.
- **Time economy:** When remaining-clock information is available, Game Summary shows a line graph of White’s and Black’s remaining time, with the same phase boundaries as the phase accuracy chart. Click a point to jump to that move, or hover a move for details.
- **Critical Moments:** Hovering a best or worst move shows think time, and the remaining clock before the move when that time is known. Worst moves played with little time left are marked **low time**.

## Enhancements

- **Board widget layout:** Widget padding is more even around the board, the drop outline matches the landing spot, the evaluation bar has balanced padding on the top and bottom, and the Game Tags widget reserves space only when chips are shown.
- **Game information:** The header defaults to **Center over board**. Long names can extend past the board edges and stay inside the panel.
- **Summary graphs:** Hovering a move on the evaluation graph or the phase accuracy graph shows the extended move popup and marks the hovered point. The phase accuracy popup also shows each side’s running accuracy. The evaluation graph popup includes clock details when the game encodes clock times.
- **Comment editing:** Clock tags stay hidden in the comment dialog and are kept when a comment is saved.

## Documentation

- **User manual:** Clock widgets, Player Stats clock sections, and Game Summary clock information are documented, with additional screenshots.

---

# CARA v2.9.4 - More flow

**Release Date:** 20.12.2026

This release lets you **drag the board widgets** around the chessboard edges. The evaluation bar, material widget, Game Tags widget, turn indicator, and castling-rights widget can sit on any side, pack toward either end of that side or the center, and keep their arrangement between sessions. The layout can be locked against accidental moves and restored to the default layout.

- **Dragging:** Drag any of these widgets onto the left, right, top, or bottom edge of the board. While you drag, CARA shows a dashed outline of the landing spot.
- **Lock and reset:** **Board → Lock widget layout** keeps the current arrangement fixed until you unlock it. **Board → Reset widget layout** restores the default arrangement. 
- **Saved layout:** The arrangement and lock state are stored in your user settings and restored the next time you start CARA.
- **Evaluation bar:** On the top or bottom the bar is horizontal, with White’s advantage growing leftward from the center. When it shares a side with other widgets, it shrinks to the remaining space.
- **Material widget:** On the top or bottom the captured-piece counts and material difference use a compact row, or two columns when the available width is too narrow for one row.
- **Game Tags widget:** The widget sizes to its chips, so other widgets can sit closer. Chips align toward the board on the left and right sides. 

---

# CARA v2.9.3 - Regex Editor & Player Stats KPI hover tips

**Release Date:** 01.11.2026

This release introduces a shared **Regex Editor** for building and testing regular expressions in **Bulk Operations**, **Search Games**, and **Player Stats**, implements the same KPI tooltips from **Game Summary** also to **Player Stats** and includes a few improvements of the **light** and **scholar** themes.

## New Features

- **Regex Editor:** A reusable dialog to build and test regular expressions with sample highlighting, building blocks, example patterns, and save/load. Open it from the small `.*` control on regex fields.
- **Bulk Operations:** Regex find/replace for PGN header tags can use the Regex Editor.
- **Search Games:** The **matches regex** operator is available on suitable criteria, with the same Regex Editor.
- **Player Stats – regex player filter:** Tick **Regex** next to the player control to aggregate stats for every name that matches a pattern (case-insensitive). If the expression matches both the White and Black side players of any particular game, the game is counted from White's side.

## Enhancements

- **KPI hover tips:** The themed KPI explanation popup is shared between Game Summary and Player Stats.
- **Average CPL scale:** The amateur band on the Average CPL skill guide extends to 120.
- **Themes / UI:** Light and Scholar theme refinements for inputs, Find fields, buttons, and search/regex panels.

## Documentation

- **User manual:** New Regex Editor section; floating chapter chip while scrolling

---

# CARA v2.9.2 - Game Summary improvements & better AI chat error handling

**Release Date:** 13.10.2026

This release further improves the **Game Summary** with **phase accuracy rings**, **White/Black pie comparison** on hover, and **KPI explanation tips** with skill-range guides. It also adds a large-font **evaluation bar** hover tip, clearer **AI Chat** messages when replies hit the output token limit, and a warning when Manual Analysis WDL display is on but `UCI_ShowWDL` is off.

## New Features

- **Phase accuracy meters:** Game Summary shows dual-ring Opening / Middlegame / Endgame accuracy meters for White and Black.
- **Classification pie comparison:** Hovering a move-classification pie overlays the other side’s shares for a quick White/Black comparison.
- **KPI hover tips:** Key statistics values show a themed explanation popup with a skill-range scale for the hovered metric.
- **Evaluation bar tip:** Hovering the evaluation bar shows the current score in a large, easy-to-read tip.

## Enhancements

- **AI Chat errors:** When the model hits its output token limit (or returns an empty truncated reply), CARA shows a clearer message—including reasoning-token usage when available—instead of a generic empty-response error.
- **Engine settings / WDL:** Saving engine parameters warns if Manual Analysis “Show W/D/L probabilities” is enabled but `UCI_ShowWDL` is still off on the Manual Analysis tab.

---

# CARA v2.9.1 - Move-link previews & integrated miniature board settings

**Release Date:** 30.09.2026

This release adds fancier **move-link tooltips** with miniature boards in **game summary**, **AI Summary/Chat** and **Notes**, and centralizes **miniature board scale and arrow** options under a new **View → Miniature Boards** menu. It also fixes a bug with newer Anthropic models (Opus 5.0 and above).

## New Features

- **Move-link tooltips:** Hovering linked moves (in Game Summary, AI Summary/Chat or Notes-View) shows a new fancy themed tooltip popup with a miniature board.
- **View → Miniature Boards:** Per-surface scale presets (Manual Analysis, Opening Explorer, Game Summary highlights, Opening Encyclopedia, Tooltips) and arrow visibility toggles in one place under the View menu.

## Enhancements

- **Shared miniature board styling:** Common base size and arrow proportions from style configs so previews look consistent across surfaces.
- **Opening Explorer density:** Compact layout uses a config-defined board scale relative to comfort layout.

## Bug Fixes

- **AI Summary/Chat:** Fixed a bug where responses from Claude Opus 5 and newer models wouldn't be read correctly and the app would show an "Empty API response" message instead.

---

# CARA v2.9.0 - Maintenance Release

**Release Date:** 24.09.2026

This release adds **context-sensitive Help** buttons across major dialogs (opening the HTML manual at the matching section), updates **Get Stockfish** for the current universal Stockfish binary download, refreshes the **user manual**, and improves **Linux** packaging and desktop behavior (Wayland/X11, xkb).

## New Features

- **Dialog Help:** Most dialog windows now include a Help icon that opens the HTML user manual at the relevant section.

## Enhancements

- **HTML user manual:** Content and anchors updated to match the new in-dialog Help links and related topics.
- **Group box headers:** More consistent cross-platform styling of group box titles.
- **Linux app bundles:** Improved Qt platform / xcb / xkb packaging so GNOME Wayland and common distros (specifically Fedora) start more reliably without shadowing incompatible system libraries.

## Bug Fixes

- **Get Stockfish:** Download/install works with Stockfish’s current universal binary packaging. Minor layout polish in the Get Stockfish wizard.
- **Database table:** Fixed a crash when importing games from online after switching application themes.

---

# CARA v2.8.9 - Performance & Bug Fixes

**Release Date:** 31.08.2026

This is a small **maintenance and bugfix** release focused on improving performance when working with **heavily commented** games, fixing some edge-case bugs with **variation navigation and highlighting** and a **Linux Wayland** database-panel context-menu issue.

## Enhancements

- **PGN formatting performance:** Opening and working with games containing many comments and/or variations is noticeably improved.

## Bug Fixes

- **Variation click/highlight:** Over-disambiguated move SANs in PGN text no longer desync sideline path anchors, so variations occurring after such move SANs stay clickable and highlight correctly.
- **Variation boundaries:** Parentheses inside `{…}` comments are no longer treated as variation delimiters when matching sidelines.
- **Right-key with variations hidden:** Fixed an issue where users couldn't navigate to the last move of the game in some edge cases.
- **Linux Wayland – database context menu:** Choosing **Select mode → Replace/Append** (and similar nested table-menu actions) no longer closes and immediately reopens the context menu.

---

# CARA v2.8.8 - (Even) more customization

**Release Date:** 29.08.2026

This release lets you **show or hide detail tabs** (and their related menus), **customize and persist PGN database table columns** with a global default or per-file overrides, and it moves **repeated same-position error patterns** into their own Player Stats section.

## New FeaturesKlölkkj

- **View → Show/Hide:** Toggle which detail tabs are available (and, where applicable, their matching top-level menus). Choices are persisted in user settings. Hidden tabs stay out of the tab bar and related View shortcuts until you show them again.
- **Database table columns:** Reorder, resize, and show/hide columns on the game table (including extra columns for non-standard PGN headers when present). From a database tab’s context menu you can **Save column settings (global)** as the user-wide default, **Restore default column settings** to reset the global default to the app's recommended default settings, or use **Save column settings (this file)** / **Remove column settings for this file** for per-file settings. Note: If you restore the default column settings, your current per-file overrides remain untouched until you remove them.

## Enhancements

- **Player Stats – Repeated Position Errors:** Repeated blunders, mistakes, misses, or inaccuracies in the same position are listed in a dedicated section, separate from the general Error Patterns list. They are no longer gated by the Error Patterns %-coverage slider.

---

# CARA v2.8.7 - Variations from PV, Bulk analysis sanity checks and more polish

**Release Date:** 20.08.2026

This release adds the ability to insert a **Manual Analysis** PV line as a **Variation** into the game PGN, a **Sanity check** during bulk analysis to detect incomplete analysis results due to standby/power-saving mode interruptions, further improves the **Opening Encyclopedia** lookup and contains a lot of additional **polish**.

## New Features

- **Manual Analysis – Add Variation to PGN:** Right-click on any move in any **Manual Analysis** PV line and select **Add Variation to PGN** to add the line up to and including the right-clicked move as a Variation into the game PGN.
- **PGN - Remove Variation:** Right-click on any move that is part of a variation in the PGN pane and select **Remove Variation** to remove this variation (including its subtrees).
- **PGN - Add or edit comments inside of Variations:** Similar to the existing ability to add/remove comments for main line moves, either **double-click** an existing comment inside of a variation to edit it, or right-click on any move (including variation moves) and select **Edit comments** in order to add or edit comments.
- **Bulk Analysis - Validation:** Bulk analysis tries to detect incomplete engine analysis results and will abort processing. This can happen when the host operating system goes into a standby or power-saving mode, interrupting the UCI engine processes. Previously, this could lead to games receiving incomplete analysis data. Games that were successfully processed during the session will retain their analysis data, so users can simply re-run the process to **resume** analysis for the remaining games. Only games that pass the additional sanity check will receive the analyzed-flag.

## Enhancements

- **Opening Encyclopedia:** Lookup is more robust with optional FEN hints; tabiya miniature-board diagrams use curated `opening_eco_entry` links. The shipped openings catalog is updated.
- **Hide PGN Pane:** Collapse the PGN notation pane via **View → Hide PGN Pane** (`Ctrl+Shift+↑` / `⌘+Shift+↑`) to give more space to the detail tabs.
- **First / Last game shortcuts:** Bindable navigation shortcuts jump to the first or last game in the current database list.
- **Scrollbars:** Improved scrollbar grab-ability. Some UI improvements make grabbing onto scrollbars easier. Additionally, missing theme integration of the Encyclopedia search dropdown has been fixed.
- **Tab bar:** Overflow scroll arrows are now also integrated into the theme system to ensure consistent style throughout different platforms.
- **Defaults:** Previously disabled by default, **Indent variations** and **Enable navigating into variations** now default to **enabled** (does not overwrite existing user settings).
- **Dialogs:** Footer spacing above the bottom button row is reduced and unified across dialogs.
- **HTML manual:** Updated for Hide PGN Pane, variation editing, and related UI.

## Bug Fixes

- **PGN header tags:** Double-click editing no longer loses the existing tag value.
- **Linux Wayland:** Nested menus are parented to their grabbing `QMenu`.
- **Encyclopedia diagrams:** Fixed wrong or missing tabiya boards when linking through curated opening ECO entries.

---

# CARA v2.8.6 - Maintenance Release

**Release Date:** 17.08.2026

This is a **maintenance and bugfix** release focused mainly **opening name lookup** and **Opening Encyclopedia** name resolution, and some code refactoring.

## New Features

- **Opening Encyclopedia – Enlarge diagram:** Click the miniature board to open a larger in-dialog overlay. Close with Esc, Enter/Space, or a click.
- **Accuracy curves:** Hovering the Game Summary running-accuracy chart in the Phase Analysis section shows the move and White/Black running accuracies.

## Enhancements

- **Opening lookup:** Book lookup now follows the curated named (eco_base) positions. Interpolated in-between positions stay in-book and carry forward the last valid opening name until the next named tabiya.
- **Encyclopedia name resolution:** Lookup better resolves compound labels. Better name resolution for incomplete family-branches, specifically when sibling entries under a different family root are already available.
- **Coverage slider:** The Player Stats %-coverage slider no longer consumes mouse-wheel scrolling; resulting in a better scrolling experience.

## Bug Fixes

- **Encyclopedia articles:** Fixed some plain wrong name resolutions in the resolution table.
- **Player Stats – opening error patterns:** Fixed an issue when opening related error patterns were not correctly grouped and the %-coverage slider value was not correctly applied.


---

# CARA v2.8.5 - Missed Tactics, Improved "Best-moves" detection, and Encyclopedia Diagrams

**Release Date:** 16.08.2026

This release adds **Missed Tactics** to the Critical Moments section (when applicable), improves the selection of the top best moves, adds a running **accuracy curves** chart to the Game Summary, adds an (optional) **miniature board diagram** to the Opening Encyclopedia, and includes several further smaller refinements and bug fixes.

## New Features

- **Missed tactics:** The critical-moments section now lists top missed tactics (forks, skewers, pins, mates, free captures) based on the engine’s best move on error plies — alongside Best and Worst moves. Only shown when missed tactics have actually been detected.
- **Best-move selection:** Improved how Best Moves are selected for the summary. Classification, tactics, only-move, CPL/CPG are now factored into the decision.
- **Accuracy curves:** Black and White running accuracy curve shown in the Phase accuracy section.
- **Opening Encyclopedia - Miniature board:** Encyclopedia entries now show a diagram of the variation’s defining (tabiya) position. Visibility is toggled from the "layout" menu.
- **Player stats - Error patterns:** Added a game-coverage slider, controlling the frequency cut-off for error patterns.

## Other Improvements and Bug Fixes

- **Opening Encyclopedia:** Added 100 additional entries to the opening encyclopedia database, bringing the current number of included entries to 1400.
- **Get Stockfish wizard:** Folder browse control aligned with the Add Engine icon button style.
- **Piece SVG paths:** Shared, cleaner path lookup for main and miniature boards.
- **Various small refinements:** Various small UX/UI improvements and small bug fixes.

---

# CARA v2.8.4 - Game Highlight Revisited

**Release Date:** 13.08.2026

This release adds a **Manage Game Highlight Rules** dialog and a major refactoring of the highlight detection rules, optional writing of **move-quality NAGs** into PGN after analysis (with a configurable mapping), and several smaller UI/UX improvements.

## Game Highlight Rules

- **Manage Game Highlight Rules…:** Open **Game Analysis → Manage Game Highlight Rules…** to enable or disable individual highlight rules, choose which game phases each rule may fire in, set relative priority, and adjust composition settings.
- **Detection overhaul:** Highlight rule logic was refactored and corrected across the rule set, which should lead to more reliable detection, especially for tactical rules like skewer, fork, etc. and should also lead to improved variety. While the rules should now apply much more consistently, of course false-flags are still possible. If you observe a false positive, please share this with me with a sample PGN and why you think the rule shouldn't have been applied. I will collect this feedback for future updates. You can mail me your cases to: pguntermann@me.com

## Other Improvements

- **Update move quality NAGs in PGN:** Optional (off by default). After game analysis (single or bulk), CARA can write standard quality NAGs (`$1`–`$6`) onto mainline moves from analysis classifications. The mapping can be configured through a new **Configure Move Quality NAG Mapping…** dialog to choose, per classification, whether a NAG is written and which glyph to use. 
- **Board → Opening Encyclopedia** Added a shortcut-bindable menu item to open the Opening Encyclopedia based on the detected opening in the game.
- **Opening Encyclopedia:** Added roughly 100 additional opening variation entries; 
- **Keyboard shortcuts:** Default shortcuts for game copy / cut / paste were adjusted to be more intuitive.
- **Dialog size grip** User-resizable dialogs now show a corresponding resize-grip to better communicate which dialogs are resizable and which are using a fixed size.

## Bug Fixes

- **Bulk Operations:** Corrected row highlight color on the Light theme.
- **Copy / cut / paste:** ... now works again in text edit controls, like **Notes** - If a text-edit control has focus, it takes priority over global keyboard shortcut mappings.
- **Logic workflow fixes:** Fixed several small unnecessary processing, for example a second game analysis pass when automatic game tagging is enabled and a second persisting of user settings during app termination.
## Documentation

- **HTML manual:** Updated in connection with new features in this version.

---

# CARA v2.8.3 - Customizable Keyboard Shortcuts and Get Stockfish Wizard

**Release Date:** 07.08.2026

This release adds a **Keyboard Shortcuts** dialog for viewing and rebinding actions, a **Get Stockfish…** helper when no engine is configured yet, several new shortcut actions and Linux/UI reliability fixes.

## Keyboard Shortcuts

**Shortcuts dialog:** Open **View → Keyboard Shortcuts…** to see all bindable actions, filter them, and assign your own keys. Factory defaults can be restored

With this feature, the following new shortcuts/actions have been added:

- **Navigation: Jump to start:** Bound to `Shift+Left` by default — jumps to the starting position of the active game (ply 0).
- **Navigation: Jump to last move:** Bound to `Shift+Right` by default — jumps to the last mainline ply.
- **Navigation: Jump to first move:** Unbound by default — jumps to the first move (ply 1).
- **Navigation: Previous game:** Unbound by default — loads the previous game in the current database list.
- **Navigation: Next game:** Unbound by default — loads the next game in the current database list.
- **Navigation: Jump to next Blunder:** Unbound by default — jumps to the next analyzed Blunder on the mainline.
- **Navigation: Jump to next Miss:** Unbound by default — jumps to the next analyzed Miss on the mainline.
- **Navigation: Jump to next Blunder/Miss:** Unbound by default — jumps to the next analyzed Blunder or Miss on the mainline.
- **View: Previous detail tab:** Unbound by default — switches to the previous detail panel tab (wraps).
- **View: Next detail tab:** Unbound by default — switches to the next detail panel tab (wraps).

## Get Stockfish

**Engines menu:** When no engine is configured, **Engines → Get Stockfish…** opens a short wizard to suggested the correct build, choose a folder, download, validate, and add it.

## Other Improvements and Bug Fixes

- **Bulk Operations:** The config-driven Regex presets now allow to specify if and what part of the Find text string should be selected/highlighted, when that regex is chosen. Several additional Regex presets have been added.
- **Radio buttons:** Theme-specific radio buttons for more reliable selected/unselected appearance across operation systems (especially Linux, where previously radio buttons sometimes couldnt be distinguished between selected and unselected state when using the Light or Scholar theme).
- **Menu bar:** On macOS, for better cross-compatability, the menu bar no longer uses the native macOS rendering pipeline, instead uses the applications unified QT menu bar.
- **Opening Encyclopedia:** Added roughly 100 additional opening variation entries to the database.
- **Opening Encyclopedia:** Section separators keep a stable thickness under fractional display scaling.

## Documentation

- **HTML manual:** Updated for the Keyboard Shortcuts dialog and the Get Stockfish engine wizard mention.

---

# CARA v2.8.2 - Bulk Operations

**Release Date:** 04.08.2026

This release replaces the old separate Bulk Replace, Bulk Tag, and Bulk Clean functions with a new single **Bulk Operations** dialog for updating PGN header tags and cleaning game notation across many games in one pass. It also includes some smaller improvements and fixes.

## Bulk Operations

- **Unified workflow:** Use **File → Bulk Operations…** (`Ctrl+Shift+B` / `⌘+Shift+B`). Build a set of operations, then apply them in one go.
- **Re-usable plans:** If you perform similar operations regularly, you can save them as an operation plan and re-use it later.
- **Combined functions:** Update, Add and remove tags and PGN cleanup functionality is now exposed through the operations list, allowing you to perform multiple different kind of updates in the same run.
- **Regex presets:** The dialog now comes with a set of **Presets** for **Regular expressions** such as *Keep text before "-"* or *Remove matched text*. These presets are defined through the *config.json* configuration file, so they can also be easily amended. Of course, like before, you can still just type in the expression yourself.
- **Better UX:** The new dialog has much better UX design than the old dialogs, operations still use multi-threading for fast performance - additionally improved by the combined operations execution. The dialog remembers its state during the session.

## Other Improvements

- **Open Recent:** **File → Open Recent** lists recently opened databases for quick reopen.
- **Opening Encyclopedia:** Roughly 100 additional opening variation entries.

## Bug Fixes
- **Opening Encyclopedia:** Fixed tooltip styling issue.

## Documentation

- **HTML manual:** Updated the HTML user manual to reflect this version's updates.

---

# CARA v2.8.1 - Opening Encyclopedia Refinements

**Release Date:** 02.08.2026

This release refines the **Opening Encyclopedia** with better window sizing, entry feedback and clearer fallback handling for unfinished variation stubs.

- **Window sizing:** More flexible and free (re-)sizing of the window, with persistence - Including improved compatibility with Linux Window Managers.
- **Entry feedback:** Report issues or suggestions for an encyclopedia entry from the dialog (feedback button in the header).
- **Fallback tag:** When the displayed entry is a fallback to a parent entry, because the specific variation is not yet covered in the encyclopedia, this is indicated with a **Fallback** tag.
- **Title:** The opening title shown in the encyclopedia window now matches the entry, instead of the detected concrete opening.

---

# CARA v2.8.0 - Opening Encyclopedia

**Release Date:** 01.08.2026

This release focuses solely on the new **Opening Encyclopedia** feature, which adds encyclopedic entries for many openings and variations.

- **Integration:** When an encyclopedic entry is available, a small ⓘ symbol appears next to the opening name in the Game Information header and on opening entries in the Opening Explorer. Click it to open the article in a dedicated dialog.
- **Structure:** Each entry includes a short introduction, **Key ideas**, **Name origin**, and **History**, plus up to two illustrative images with captions and credits where available. Only Public Domain and CC0 licensed images are used. The entries contain links to the original image sources.
- **Granularity:** The database is a work-in-progress but already contains 1.000 dedicated entries, some going very deep into specific variation branches. If CARA cannot match a variation exactly, it tries to fall back to the next closest available entry for this variation branch.
- **Search:** From the dialog header, look up openings by name or ECO code. Common abbreviations such as **KID** (King's Indian Defense) are recognized, so you can type **KID b3** instead of **King's Indian Defense: b3** 

---

# CARA v2.7.9 - Variation Navigation, Board Animations, and Player Stats PDF Report

**Release Date:** 25.07.2026

This release adds optional **navigation into PGN variations**, **board animations** (piece moves and board flip), an optional **indented variation layout** in the PGN pane, and a **Player Stats PDF Report**. It also improves Opening Explorer performance and layout, and fixes several variation- and overlay-related display issues.

## New Features

- **Navigate into variations:** This is disabled by default. Enable through the PGN menu or PGN pane context menu by toggling **Enable navigating into variations**. This lets you step into sidelines when navigating moves with the cursor keys, with a branch-select overlay when multiple continuations are available. Use **up** and **down** to select the branch and use **right** or **enter** to continue on the selected branch. When reaching the end of a variation branch, press **right** twice to continue on the next mainline move.Alternatively, you can click directly into a variation move in the PGN pane to go there. When in a variation, the board uses a different color theme/style to indicate this. As with the normal board colors and styling, the "Variation-Style" can also be adjusted in the respective theme's **style_*.config** file. Variation moves can be assessed with the engine evaluation and manual analysis and be annotated, but are not processed through the Game Analysis and also do not appear in the Moves List.
- **PGN – Indent variations:** Optional layout that places each variation on a new indented line by depth (export/copy remain unchanged). This is especially useful when you have **Navigate into variations** enabled.
- **Board animations:** Animated piece movement when stepping to an adjacent ply, as well as a board-flip animation. Toggle via **Board → Enable board animations** (or the board context menu).
- **Player Stats PDF Report:** From the Player Stats context menu, **Export PDF Report** creates a multi-page printable report of the sections visible for the active profile. Similar to the game summary PDF report.

## Enhancements

- **Opening Explorer:** Faster refresh and performance optimization, small debounce for early-move navigation; layout refined to reduce redundant information; miniature boards on the played line update correctly during opening continuation.
- **Game Summary:** Evaluation graph X-axis labels show move numbers instead of ply indices.
- **HTML manual:** Clarified PDF report descriptions for Game Summary and Player Stats.

## Bug Fixes

- **Opening Explorer:** Played line miniature boards no longer get stuck if the opening eco and name remain the same, but further moves from that opening line are played.
- **Game Summary:** Evaluation graph X-axis labels show move numbers instead of ply indices.

---

# CARA v2.7.8 - Opening Explorer Layouts, Game Summary Cards, and PDF Game Report

**Release Date:** 23.07.2026

This release expands the **Opening Explorer** with Compact, Comfort, and Gallery layouts and generally improved UX, adds an optional **Cards** view for Game Summary highlights, and introduces a **PDF Game Report** export from the Game Summary context menu. It also includes a long-overdue refactor of the PGN formatter and rendering code.

## New Features

- **Opening Explorer:** Choose **Compact**, **Comfort**, or **Gallery** for the played opening path. 
- **Game Summary – Highlights Cards view:** Toggle **List | Cards** on Game Highlights. Cards show miniature boards and follow the main board’s orientation; List remains the default.
- **PDF Game Report:** From the Game Summary context menu, **Export PDF Report** creates a multi-page printable report (overview, accuracy/classification, evaluation chart, highlights, critical moments, and annotated PGN with selected mini boards).

## Enhancements

- **Miniature boards:** Shared style-config styling for mini boards across Opening Explorer, highlight cards, PV hover, and related widgets.


## Bug Fixes

- **PGN formatter:** Refactor of the PGN formatter and rendering code, resulting in overall better performance when working with complex PGNs.

---

# CARA v2.7.7 - Opening Explorer, Manual Analysis Freeze, and W/D/L Bar

**Release Date:** 22.07.2026

This release adds a new **Opening Explorer** detail tab (inspired by a similar feature of my iOS side-project Chess Recorder) for browsing the path to the current position and book continuations, introduces **Freeze Analysis** and an optional **W/D/L probability bar** in Manual Analysis, and updates the HTML user manual (including revised detail-tab shortcuts). It also fixes a small bug in the opening service lookup.

## New Features

- **Opening Explorer:** New detail-panel tab to browse the opening path that led to the current position and expand ECO book continuations from here. Embedded mini boards follow the main board’s piece set, colors, and orientation. Open via **View → Opening Explorer** (`F4`). You can directly jump to the respective opening lookup on Lichess.
- **Manual Analysis – Freeze Analysis:** Hold the currently displayed PV lines and statistics while the engine continues searching in the background; unfreeze to resume live updates.
- **Manual Analysis – W/D/L probabilities:** Optional win/draw/loss bar for the best line (PV1) when the assigned engine reports UCI WDL (engines that support `UCI_ShowWDL` - for example Stockfish and Lc0). Labeled “Win probability (best engine play)” to clarify that values reflect strong engine self-play style outcomes, not human opening statistics.

## Bug Fixes

- **Opening service:** More reliable handling when a line leaves book and later re-enters a known ECO position.

## Documentation

- **HTML manual:** Documented Opening Explorer, Freeze Analysis, and the W/D/L bar; corrected F-key mappings for all detail tabs.

---

# CARA v2.7.6 - Player Stats Profiles, UI Improvements, and Bug Fixes

**Release Date:** 29.04.2026

This release introduces **Player Stats Profiles**, allowing users to maintain multiple player stats configurations and switch between them (similar to the Moves List profiles). It also includes a number of **UI improvements** across dialogs and views as well as several **bug fixes**.

## New Features

- **Player Stats Profiles:** Create and switch between different Player Stats configurations via a profile system. (For example: Different profile for analyzing human players and chess computer performances)

## Enhancements

- **Brilliant move detection:** Added new "Exclude already winning" option with configurable threshold, configurable in the Classification Settings dialog and default enabled with CPL threshold of 600cpl.
- **Player Stats Time-Progression Charts:** Improved tooltip hover behavior on time series / progression charts, so the indicator follows the smoothed line.
- **Dialog layouts** Multiple dialogs were refined for better usability on low-resolution displays and/or very high DPI scaling (including engine configuration, classification settings, and bulk PGN tag replacement dialogs).
- **Engine / UCI efficiency:** Improved handling of terminal positions to avoid unnecessary engine queries and false indications (different UCI engines behave differently to receiving an already terminal position, so the app handles terminal position itself in order to assure correct indication)
- **Save-as flow:** Simplified and improved the “Save PGN Database as…” behavior, resulting in faster saving.
- **Accuracy distribution chart:** Updated the default profile (default) bin-density setting to 'auto' instead of 'more'.

## Bug Fixes

- **Bulk analysis:** Fixed a potential rare crash in bulk analysis under certain conditions.
- **Manual analysis:** Fixed incorrect mate notation display in some scenarios.
- **Evaluation bar:** Fixed rare edge cases where the evaluation bar could show incorrect evaluations, especially when navigating back and forth from a terminal position.
- **Player Stats View:** Fixed unnecessary refresh behavior of the player selection dropdown and fixed several layout issues.
- **Engine configuration dialog:** Fixed path display/eliding behavior in the engine configuration dialog.

## Documentation

- **HTML manual:** Updated the manual as part of the release update (Player stats profiles).

---

# CARA v2.7.5 - Positional Search, Castling Rights Widget, and Light Theme Update

**Release Date:** 24.04.2026

This release adds **positional search** capabilities to the **Search Games** dialog, introduces a new **toggleable castling-rights board widget** and further improves the **light theme** (including integration of the **Kosal** chess pieces SVG set by **philatype**). It also includes various small UI/UX refinements.

## New Features

- **Search Games – Positional search:** New search criterion to find games by position.
- **Board widget – Castling rights:** New toggleable castling-rights widget.

## Enhancements

- **Light theme update:** Refined styling and visuals, including integration of the **Kosal** chess pieces by **philatype**. (https://github.com/philatype/kosal)
- **Notes view:** Added a **Save notes to current game** button to the Notes toolbar.
- **General UI polish:** Several small usability and layout improvements across dialogs and views.

## Bug Fixes

- **Bulk tag operations / view refresh:** Fixed a brief visual glitch where game summary / player stats sections could appear disjointed after bulk tag replacement.

## Documentation

- **HTML manual:** Updated to cover the new castling rights widget and positional search, with additional small improvements.

---

# CARA v2.7.4 - Maintenance Release

**Release Date:** 22.04.2026

This release focuses on **bug fixes** and (even more) **UI polish**. It also improves the **Add/Remove PGN tags** function by allowing users to remove multiple tags at once. 

## Enhancements

- **Manage Game Tags dialog:** Simplified/reworked layout for better cross-platform compatibility.
- **Bulk add/remove PGN tags:** Added the ability to remove **multiple tags at once**.
- **Engine setup defaults:** Improved default thread settings when adding new engines.
- **Player Stats:** Small UI improvements for readability and navigation, especially on the **light theme**
- **Manual Analysis:** Improved the info line display and made small UI refinements.
- **Minor UI improvements:** Small UI polish here and there.

## Bug Fixes

- **Opening detection:** Fixed cases where the most specific opening variant was not always returned.
- **Bulk tag operations:** Fixed an issue where fixed roster tags (non-removable) could be selected for removal.

---

# CARA v2.7.3 - Scholar Theme, Revised Dialog Layouts and more UI Polish

**Release Date:** 19.04.2026

This release builds on the improvements of the last release by further streamlining and polishing the user interface, refining the theming system, and introducing a new prebuilt **scholar** theme. Dialogs now size from layout rather than fixed configured heights to provide a better visual consistency between different platforms.

## New Features

- **Scholar theme:** New prebuilt theme available alongside the existing built-in themes. This theme also comes with a new set of chess piece SVGs, even though they are a bit extravagant.

## Enhancements

- **Dialog sizing:** Reworked dialogs to use layout-driven sizing instead of fixed configured heights, improving consistency across different platforms and themes.
- **UI and themes:** Additional UI and theme refinements in all prebuilt themes.
- **Configuration validation:** Stricter validation of configuration files.

## Bug Fixes

- **PGN header tags:** Fixed a bug that allowed users to add new PGN header tags with invalid PGN header names.

## Documentation

- **User manual:** Improvements to the HTML user manual.

---

# CARA v2.7.2 - Themes!, Config Restructuring and UI Polish

**Release Date:** 16.04.2026

This release introduces a **theming system** with **hot switching** and includes an additional **light theme** as an example. To enable this, the `config.json` configuration file has been refactored, with behavioral settings remaining in `config.json` and styling-related settings being extracted into new `style-*.config.json` files. Additionally, the config files now support **defining constants** to ease theme creation.

It also includes some additional **UI polish** and fixes some inconsistencies in the **default theme**.

## New Features

- **Theme switching:** Switch between themes directly in the application. A built-in **light theme** is included as an example and foundation for further user-defined themes. Hot-switching themes can be done through the **View** menu.

## Enhancements

- **Split configuration settings:** Styling and behavioral settings are now separated into dedicated config files, improving structure and maintainability.
- **Config constants/placeholders:** Added support for reusable constants/placeholders in `config.json` and `style-*.config.json` files to reduce duplication and simplify config changes.
- **UI/UX refinements:** Several small UI/UX refinements have been implemented as a side effect of testing the theming system.

## Bug Fixes

- **Brilliant move tag/icon:** Fixed an issue where the **brilliant** move tag and icon were not shown when `append_depthlevels_to_classification_text` was enabled.
- **PGN formatter:** Fixed some additional small issues with the PGN formatter.


## Documentation

- **User manual:** Updated the HTML manual and screenshots to cover the new theme-switching functionality and light theme example.

---

# CARA v2.7.1 - Bug Fixes and Performance Optimizations

**Release Date:** 11.04.2026

This is mainly a **bug fix** and **performance optimization** release, with a few small **enhancements**. It adds a new **Sharp** built-in **game tag** (with **auto-tagging**, triggered when both players demonstrate god-like precision throughout the game) and **profile switching** from the **Moves List** context menu. 

## New Features

- **Sharp game tag:** New pre-defined tag and **auto-tagging** rule for games where **both players** demonstrated very high precision. **Note:** If you are using an existing user_settings file from the previous release, likely if you use the macOS version, you need to toggle it on first through the **Game Analysis → Select Tags for Auto-Tagging** menu.
- **Moves list profiles:** Switch **column profiles** from the **Moves List** context menu.

## Enhancements

- **Player Stats:** Noticeably faster refresh when updating the view.
- **AI model discovery:** Added **OpenAI “-pro”** models (for example **gpt-5.4-pro**) to the exclude list in config.json, after experimental support for the v1 response API showed they are practically unusable for this use-case (taking too much time to provide a response, even with low-reasoning setting).

## Bug Fixes

- **Player Stats:** Restored correct behaviour for **section visibility** toggles and persistence
- **PGN:** Minor **formatter** fixes related to **NAGs**
- **Moves list profiles:** Fixed a bug preventing actual removal of profiles and non-persisting column width changes.
- **Application shutdown:** Fixed a bug where user settings were persisted twice during the application shutdown procedure.

## Documentation

- **HTML user manual:** Improved **mobile** layout and readability on narrow viewports.

---

# CARA v2.7.0 - Game tags polish, Selective Auto-Tagging and menu icons

**Release Date:** 10.04.2026

This release extends **Game tags** functionality by allowing users to **show/hide** and **re-color** the built-in tags, as well as changing the colors of custom tags without having to delete and re-add them. It provides **selective auto-tagging**, allowing users to choose which tags are applied through **Game Analysis** by (de-)selecting them under **Game Analysis → Select Tags for Auto-Tagging**. **Brilliant Move** has been added as an additional Auto-Tag, and will apply to games where at least one brilliant move was detected.

It implements a clearer naming convention to **differentiate** between **PGN header tags** and **Game tags** throughout the application. Menus and submenus now include **icons**.

## New Features

- **Brilliant move auto-tag:** New **auto-tagging** rule for games tagged as **Brilliant move** (alongside existing analysis-derived rules).
- **Per-tag auto-tagging:** Enable or disable **auto-tagging** per tag via the **Game Analysis** menu (check/uncheck individual tags).
- **Menu and context menu icons:** Themed icons across the **menu bar** and **context menus**.

## Enhancements

- **Naming clarity:** Distinct naming for **PGN header tags** versus **Game tags** across the UI.
- **Improved Game Tag management:** Visibility of pre-defined tags can be toggled on/off via the **Manage Game tags** dialog. Colors of custom tags can be changed without having to remove and re-add the tag.
- **Bulk replace PGN header tags:** Dialog refinements; **HTML manual** expanded with **regex** usage examples.
- **Bulk analysis:** Spin boxes support **direct keyboard entry** while keeping **mouse-wheel** support.
- **Manage game tags:** Clearer **hover** styling for tags.
- **Notes view:** Context menu brought in line with other **context menus** (styling and behaviour).
- **Game Info centering:** Through the **Board** menu, users can chose if the Game Info section should be centered on the view or centered on the chessboard.

## Bug Fixes

- **Linux:** Mitigated a **crash or freeze** tied to multithreading behaviour on some systems.

## Documentation

- **User manual:** **HTML** manual and **screenshots** updated for **game tags**, **metadata**, **bulk replace**, and other small changes.

---

# CARA v2.6.10 - Maintenance / Bug Fix Release

**Release Date:** 09.04.2026

This is a small maintenance release containing only bug fixes for issues that slipped through with the last release.

## Bug Fixes

- **Moves List / PGN pane:** Fixed an issue where editing move comments via the Moves List didn't properly refresh the **PGN pane** rendering.
- **Linux App Bundles:** Fixed a **segmentation fault on keyboard input** on some Linux distributions (e.g. openSUSE Tumbleweed) caused by a bundled `libxkbcommon` mismatch.
- **Game Tags widget:** Fixed widget positioning when toggling the evaluation bar or coordinates.
- **PGN export:** Fixed edge-case where the `fixed_width` PGN export could produce malformed output (missing spaces).

---

# CARA v2.6.9 - Game Tagging, Auto-Tagging, UI/UX refinements

**Release Date:** 08.04.2026

This is a big release. Notably, it introduces a **game tagging** system with a **board-attached Game Tags widget**, optional **auto-tagging** after analysis (with configurable thresholds), full integration with the search function and the database view, including a "Select rows with/out this tag" option- and the ability to create your own custom tags. 

It adds **context menus** on the chessboard and PGN pane. **Player Stats** gains **interactive** comparison on the **move accuracy** pie chart and **performance by phase** bars (hover to compare the selected player with opponents), a more **configurable activity heatmap** (including layout and calendar-related options), and **restructured graph submenus**. 

**Chess.com** online imports now use **proper rate limiting** and retry on failure. Improved **Player Stats** refresh behavior, **PGN** output formatting bug fixes.

## New Features

- **Game tags:** Assign **custom labels** to games (separate from PGN header tags), shown as **chips/bubbles** in the database view and in the optional **Game Tags widget** next to the chessboard. Create and color tags via **Tags → Manage tags…**, assign them from the **Tags** menu or by **right-clicking** the widget.
- **Auto-tagging:** After **game analysis**, CARA can apply tags automatically using **analysis-derived rules** (for example **Blunder-decided**, **Clean win**, **Missed win**, **Opening disaster**, **Endgame grind**, **Chaotic game**). Toggle auto-tagging from the **Game Analysis** menu; thresholds are configured in `config.json`. Refer to the manual for details.
- **Board and PGN context menus:** **Right-click** the chessboard or the **PGN** notation pane for quick access to actions that mirror the corresponding **menu bar** entries.

## Enhancements

- **Player Stats – chart interactivity:** On the **move accuracy** (pie) and **performance by phase** sections, **hover** the chart to compare the **selected player’s** share with **opponents’** for the same move classes or phases.
- **Player Stats – activity heatmap:** **More display and behavior options** (date ranges, month dividers) and small **menu** refinements for Player Stats graphs.
- **Import from Chess.com:** **Rate limiting** aligned with platform expectations for more reliable online imports, including better error handling and retry-logic.

## Bug Fixes

- **Player Stats:** Avoids **unnecessary recalculation** when the database view updates **without** meaningful content changes.
- **PGN:** Fixed **minor formatting** issues in the PGN **formatter**.
- **Bulk analysis:** The **no engine configured** message now **matches** the style of similar messages elsewhere.
- **UI:** Reduced **ambiguity** in **context menu** background coloring.

## Documentation

- **User manual:** HTML manual updated for **game tags**, **auto-tagging**, **board/PGN context menus**, **Player Stats** (heatmap and interactive charts), and related **menus**.

---

# CARA v2.6.8 - Expanded Player Stats and Bug Fixes

**Release Date:** 05.04.2026

This release substantially extends the **Player Stats** view with new **calendar-based progression charts** (**Accuracy progression**, **Move quality progression**, **ACPL progression by phase**), a **configurable activity heatmap**, richer **chart customization** (including context-menu toggles for time-series charts), and reworks the **accuracy distribution** chart to match the newer implementations.

**Player Stats** is now **fully customizable**: you can **show or hide** individual sections to match your preferences. It also improves narrow-layout behavior, addresses a **rare crash** during bulk analysis when stats **recalculated intermittently**, fixes **missing window borders** on some **Linux** variants, and updates the **HTML user manual** for the new capabilities.

## New Features

- **Player Stats – Customization:** Use **menu toggles** to show or hide **any section**.
- **Player Stats – Accuracy progression:** For games with usable **PGN dates**, buckets games along a **calendar** timeline and plots **median** per-game accuracy (combined, as White, and as Black).
- **Player Stats – Move quality progression:** Uses the same **calendar** time bins as Accuracy progression. In each bin, plots **median** per-game shares of **best moves**, **top-three moves**, and **blunders** as three lines on one chart.
- **Player Stats – ACPL progression by phase:** Uses the same **calendar** time bins as Accuracy progression. In each bin, plots **median** per-game **ACPL** (average centipawn loss) for **opening**, **middlegame**, and **endgame** separately (lower is better).
- **Player Stats – Activity heatmap:** New **configurable** chart of when games were played (requires **PGN dates**).

## Enhancements

- **Accuracy distribution chart:** Reworked to align with **newer chart implementations**.
- **Player Stats – UI/UX:** Clearer indication when statistics are **(re-)calculating**.
- **Player Stats – Narrow layouts:** Better **narrow-width** / **reactive** layout behavior in the Player Stats view.

## Bug Fixes

- **Player Stats:** Fixed a rare **stack overflow** issue during **bulk analysis** when stats were recalculated intermittently.
- **Linux (amd64, Wayland):** Fixed **missing window borders** on some amd64 **Wayland** configurations.

## Documentation

- **User manual:** HTML manual updated with expanded **Player Stats** documentation and follow-up refinements.

---

# CARA v2.6.7 - Linux App Bundles, Faster Player Stats and UI Polish

**Release Date:** 31.03.2026

This release introduces **Linux support** via pre-built Linux amd64 and aarch64 App Bundles, improves **performance** during Player Stats calculation (notably error-pattern detection), and includes multiple **UI refinements** across dialogs for a more consistent look and feel.

## New Features

- **Linux support (App Bundles):** Linux builds are now available as pre-built App Bundles (per-architecture tarballs). Tested with GNOME (Debian, Ubuntu) and KDE Plasma (Fedora).

## Enhancements

- **Player Stats performance:** Improved computation performance during Player Stats calculation, including faster error-pattern detection.
- **UI consistency:** Standardized dialog button order/alignment so **Cancel/Abort** options are always on the left and **OK/Accept** options are always on the right side, as well as additional layout refinements mostly for better Linux compatibility.
- **User manual:** Updated the HTML manual to reflect Linux availability and added guidance on recommended chess engines.

---

# CARA v2.6.6 - Move Comment Editing, Database Drag & Drop, and Metadata Context Menu

**Release Date:** 28.03.2026

This release adds **editing of main-line move comments** from the Moves List and the PGN pane, **drag-and-drop** in the database view, and a **right-click context menu** for the Metadata view. It refines how stored game analysis is read back from the PGN tag, improves the bulk-replace summaries, adjusts the default miniature-board preview scale in manual analysis, and contains some minor bug fixes and refactorings.

## New Features

- **Move comment editing:** Edit main-line comments from the **Moves List** (double-click the Comment column, or right-click and choose **Edit Comments**) and from the **PGN** pane (double-click inside a main-line comment when **PGN → Show Comments** is enabled). The dialog allows editing White's and Black's comments for the given full move.
- **Database view – drag and drop:** Drag one or more **PGN files** from the file explorer/finder onto the database panel view to open them, equivalent to opening the files through the File menu.
- **Metadata view – context menu:** Right-click the metadata table to **copy** the value of the cell under the cursor, or **copy the full table** as CSV or TSV to the clipboard. Similar to the Moves List context menu options.

## Enhancements

- **Manual analysis – miniature preview:** Default scale factor for the optional miniature board preview when hovering principal-variation moves is increased from **1.0** to **1.25**.
- **Welcome message:** Improved formatting of the application welcome message.
- **Bulk replace:** Refactored summarization logic for bulk replace operations.
- **User manual:** Updated the HTML manual to describe editing move comments.

## Bug Fixes

- **Bulk replace:** Fixed misleading summary information.
- **PGN comments:** Fixed parsing when non-standard tags appear inside comments in certain move/annotation contexts.

## Refactoring and Technical Improvements

- **Analysis tag handling:** Refactored deserialization of the CARA analysis metadata tag when loading games.

---

# CARA v2.6.5 - Better Notes, Some minor UI/UX Improvements and Bug Fixes

**Release Date:** 18.03.2026

This release improves overall UX, enhances the Notes View and fixes some bugs. You can now click directly on the Evaluation Graph to jump to the corresponding move, the Notes view was improved for better Move Detection/Formatting and gained the ability to use Markdown formatting, like `# Headers`, `**bold**`, `*italic*`, `***bold and italic***`, etc. It fixes several small bugs and includes some minor UI/UX improvements.

## Enhancements

- **Evaluation graph navigation:** Click on the Evaluation Graph in the Game Summary view to navigate directly to the corresponding move.
- **Notes view – Markdown support:** The Notes view now supports a limited subset of markdown formatting syntax. The manual includes a detailed description. Additionally when you select a text in the Notes view, you can use corresponding toolbar buttons instead of directly entering the markdown syntax.
- **User manual:** Updated HTML manual

## Bug Fixes

- **Database view – PGN preview:** Fixed a bug where the displayed PGN column in the database view didn't update when the game model updated, for example when changing PGN tags.
- **Player Stats:** Fixed an issue where the player dropdown could stay empty when switching databases while using “Active Database” as the source.
- **Notes view:** Fixed false positives in the move SAN detection logic.

## Refactoring and Technical Improvements

- **Notes move formatting:** Refactored Notes move parsing/linking and added corresponding unit tests.

---

# CARA v2.6.4 - Notes View, Move Classification Badges and Custom LLM Endpoints

**Release Date:** 15.03.2026

This release adds a **Notes view** for entering and persisting game notes, **toggleable move classification icons/badges** on the chessboard, and a **custom OpenAI-compatible API endpoint** option for the AI chat integration. 

## New Features

- **Notes view:** Dedicated panel to write and edit free-form notes per game. Move notation in the text (e.g. <code>1. e4</code>, <code>13... Rb7</code>) is automatically detected and linked—moves that appear in the current game become clickable so you can jump to that position. Use **Notes → Save Notes to current game** (<code>Ctrl+Alt+N</code>) to attach them to the current game; notes are written to the PGN file when you save the database.
- **Move classification badges on chessboard:** Toggleable move classification icons/badges on the chessboard, similar to chess.com, to show brilliant moves, mistakes, blunders, etc. directly on the board. Badges become available once the game has been analyzed. Can be enabled or disabled through the Board menu (**Board → Show Move Classification Icons**, <code>Alt+4</code>).
- **AI chat – custom API endpoint:** Option to use a custom OpenAI-compatible API endpoint for the AI chat integration (e.g. local LLMs via LM Studio, Ollama, or your own server). This is an advanced feature: you need to install, run, and configure a compatible server and model yourself; the manual (section 7.9) provides some partial guidance. Responses from local models may not match the quality of top-tier cloud providers (e.g. OpenAI, Anthropic)—they can be less accurate, less consistent, or occasionally wrong or off-topic; use at your own discretion.

## Enhancements

- **AI Model Settings Dialog:** Improved the dialog for better UI/UX.
- **AI Summary View:** Improved the AI Summary/AI Chat view UI/UX.
- **User manual:** Updated HTML manual with documentation for the new Notes view and additional guidance on local LLM usage.

## Bug Fixes

- **Copy AI Responses** Fixed an issue where the right-click context menu on the AI Sumamry view would not allow copying AI resposnes to the cliopboard.

---

# CARA v2.6.3 - Extended and Improved Player Stats

**Release Date:** 10.03.2026

This release expands the Player Stats view with opening and endgame trees, a new accuracy-over-game-duration chart and new error patterns for detecting recurring blunders, misses, mistakes and inaccuracies. 

## New Features

- **Opening tree:** New opening tree view in the Player Stats panel showing the selected player's repertoire/played openings as an expandable tree with performance and accuracy per branch, including opening phase accuracy and overall game accuracy values. The columns are sortable and tree nodes can be expanded and collapsed, right-clicking allows to expand/collapse all nodes.
- **Endgame tree:** Similar new tree-view that groups reached endgame types.
- **Accuracy over game duration:** New line chart with two lines: one for the selected player's running average accuracy over the course of their games, and one for the average of all opponents in those games. 

## Enhancements

- **Error patterns:** New error detection patterns to detect recurring blunders, misses, mistakes and inaccuracies made in the same position. Additionally, existing error patterns were updated to include the referenced moves when clicking the "View" buttons, so that users can directly navigate to the respective moves.


## Bug Fixes

- Some minor bug fixes and UI/UX improvements.

---

# CARA v2.6.2 - Maintenance Release

**Release Date:** 06.03.2026

This release adds **selection mode and selection inversion** to the database view context menu and a **Selected Games** source option in the Player Stats view. It fixes several bugs, improves database view scrolling "performance" and updates the HTML user manual.

## New Features

- **Player Stats – Selected Games source:** Two new options in the Source dropdown in the Player Stats view: **Selected games (All Open Databases)** and **Selected games (Active Database)**. Statistics are then computed for the respective selection and update when the selection changes.
- **Database view – context menu (selection):** **Select mode** submenu with two options: **Replace** (default) replaces the current selection when using "With this value", "With not this value", etc.; **Append** adds the matching rows to the current selection instead of replacing it. **Invert Selection** flips the current selection, e.g. currently selected rows become unselected and unselected rows become selected.

## Enhancements

- **Database view:** Improved scrolling performance by truncating displayed PGN information. The full PGN is still available for exporting, only the display value is truncated. Can be configured through `config.json` with `ui.panels.database.pgn_col_max_chars`.
- **Documentation:** Updated the HTML user manual.

## Bug Fixes

- **Parallel processing:** Fixed ProcessPool issue on systems with more than 61 cores (like AMD Threadripper PRO 5995WX)
- **Game analysis – CPL2/CPL3:** Fixed CPL2 and CPL3 calculation when lower/upper bound info lines are present.
- **Game analysis – moves list:** Fixed CPL2/CPL3 and Best2/3 columns not being cleared when starting a new game analysis.
- **Search results – copy games:** Fixed crash when copying selected games from the Search Results tab.
- **Player Stats – bulk analysis:** Fixed a rare crash predominantly happening on slow Windows computers when player stats update during bulk analysis.

---

# CARA v2.6.1 - Significant Moves, Database Context Menu and Fixes

**Release Date:** 02.03.2026

This release adds a **new Significant Moves** section to the Player Stats view (Brilliant, Misses, Blunders). The section opens a Search Results tab listing those moves; opening a game from the list then navigates to the corresponding move. It adds a **right-click context menu on the database table** with row selection, CSV/TSV export, and copy/cut/paste games, and introduces a **TimeControl column and derived TC Type column** in the database view, as well as TimeControl/TC Type filters in the search dialog. It also includes aggregation and display fixes for player stats, a **UCI and logging fix**, and **CI/test improvements**.

## New Features

- **Player Stats – Significant Moves:** New section with three rows: **Brilliant Moves**, **Misses**, and **Blunders**. Each shows count and percentage of moves and a "View N →" button that opens a Search Results tab listing those games with a reference to the specific move. When you open a game from that list, the game opens at the corresponding move so the brilliant move, miss, or blunder is shown directly. Configurable via `significant_moves.brilliant_moves.max_moves`, `misses.max_moves`, and `blunders.max_moves` in config.
- **Database view – context menu (row selection):** Right-click on the database table: **Select rows** submenu (With this value, With not this value, With empty value, With not empty value), **Select all rows**, **Unselect all rows**.
- **Database view – context menu (export):** **Copy table as CSV/TSV** and **Copy selected rows as CSV/TSV**. Line breaks are normalized so each game becomes a single line, and CSV/TSV export behavior (delimiter, escaping, and quoting) is configurable via the existing `ui.panels.detail.moveslist.copy_table` settings in `config.json` (shared between the moves list and database table).
- **Database view – context menu (games):** **Copy Game** (PGN of the row under the cursor), **Copy selected Games**, **Cut selected Games**, **Paste Game(s)** (into the table where the menu was opened).
- **TimeControl in database and search:** TimeControl column and derived TC Type category in the database view. The mapping from raw time control strings (e.g. `5+3`, `15+10`, `90+30`) to higher-level TC Types (blitz/rapid/classical, etc.) is configurable via `time_control_categories` in `config.json`. TimeControl and TC Type are also available as search options in the search dialog.

## Bug Fixes

- **Player Stats – calculations:** Fixed several aggregation and percentage calculation issues in the Player Stats view.
- **UCI Communication Layer:** Fix for engines that send empty lines between UCI responses.
- **Logging service:** Fixed issue with closing handlers.
- **Player Stats view:** Fixed crash during bulk analysis when a deferred layout update ran after the stats content had been rebuilt.

## Refactoring and Technical Improvements

- **Tests and CI:** Unit test suite refactored to `unittest`; additional test cases (time control utils, date matcher, material tracker) and planned test cases document. GitHub Actions run tests on the development branch.

---

# CARA v2.6.0 - Player Stats, UX Improvement and separate Brilliancy Engine task

**Release Date:** 28.02.2026

This release expands the Player Stats view with additional KPIs and min/max ranges and a new Accuracy Distribution chart, adds a dedicated engine role for Brilliant Move Detection, and adds right-click context menus to the moves list, manual analysis PV lines, and database tabs. The Engine Settings dialog has been refactored for better usability, and path display truncation improves dialogs when working with long file paths.

## New Features

- **Player Stats – KPI section:** Overview metrics now show min and max across the analyzed games. Best Move % and Blunder Rate were added.
- **Player Stats – Accuracy Distribution:** New chart showing how accuracy varies across games.
- **Player Stats – Top/Worst Games:** New "Top/Worst Games by performance" section.
- **Engine submenu:** "Set for all tasks" option to apply the selected engine to all tasks.
- **Brilliant Move Detection:** Separate engine role/task for Brilliant Move Detection, so a dedicated engine can be used for this task.
- **Manual analysis PV lines:** Right-click context menu to copy PV lines to the clipboard.
- **Moves list:** Right-click context menu with options to copy single values or the complete table.
- **Database tabs:** Right-click menu with "Close" and "Close all but this".

## Enhancements

- **Engine Settings Dialog:** Improved usability and path display truncation for long paths.
- **Bulk dialogs:** File/path truncation for long filenames in Bulk Clean, Bulk Add/Remove Tags, and Bulk Replace Tags dialogs.
- **Player Stats – Error patterns:** "Player stats View" now opens matched games in a search tab.
- **Documentation:** HTML manual updated with latest features and screenshots.

## Bug Fixes

- **Player Stats:** Fixed minor issues in player stats calculation.

## Refactoring and Technical Improvements

- **Engine Settings Dialog:** Refactored for better separation of concerns between controller and view.
- **Migration Service:** New Migration Service class to orchestrate settings and other migration operations on startup.
- **Move analysis service:** Simplified CPL calculation logic and removed obsolete legacy code for brilliant move classification.

---

# CARA v2.5.10 - Brilliant Move Detection Fixes

**Release Date:** 22.02.2026

This is a patch release that fixes two bugs in the brilliant move detection system: a CPL (Centipawn Loss) calculation bug that could lead to some false positives, and an issue where missed moves were not counted as errors.

## Bug Fixes

- **CPL Calculation**: Fixed a bug in the CPL comparison logic used during brilliant move detection. The CPL calculation methods in the move analysis service were refactored and simplified, including the handling of mating positions (`calculate_cpl_for_mate`), ensuring correct comparisons when determining whether a move qualifies as brilliant.
- **Missed Moves as Errors**: The system now treats missed moves as errors by default. This can be customized in the config.json configuration file.

---

# CARA v2.5.9 - Improved Brilliant Move Detection

**Release Date:** 20.02.2026

This release introduces significant improvements to the brilliant move detection system and includes various bug fixes and UI enhancements. The evaluation bar now updates more smoothly when navigating moves, and no longer shows wrong or no updates in mating positions. Some PGN formatting edge-cases have been fixed.

## Enhancements

### Brilliant Move Detection
**Big Thanks to Tibono2** from the HIARCS Chess forums (https://hiarcs.net/forums) for the idea and his subsequent vital contributions to make this feature possible.

CARA's brilliant move detection system has been significantly improved with better accuracy and reliability. The system is based on the principle idea that brilliant moves often appear suboptimal when analyzed superficially but reveal their strength only through deeper calculation. By re-analyzing moves that were identified as very strong moves at full depth, but checking how they appear at shallow analysis depths, the system identifies those moves, which require deeper understanding to appreciate. 

Users can fine-tune the detection system through the Move Classification Settings dialog. The shallow depth range (default: depths 3-7) determines which analysis depths are checked, while the minimum agreement requirement (default: 3 depths) controls how many shallow depths must classify the move as an error before it's marked as brilliant.

### Minor Improvements
- **Increased Default Movetime**: Increased default movetime when adding new engines from 300ms to 750ms, providing more accurate analysis results by default. Of course users may still change the engine configurations at any time in the engine configuration dialog.
- **Improved Tooltips**: Minor improvements to tooltip formatting
- **Improved PGN Copying**: Enhanced copying of filtered PGN text from the PGN pane, ensuring proper formatting and content preservation. (Please note that in most cases, copying the PGN using the Edit menu / Copy PGN should be preferred)
- **Open User Data Directory**: Added option in the Help menu to open the resolved user data directory in Explorer (Windows) or Finder (macOS), making it easier to access configuration files and user data
- **Documentation Viewer**: Added a dialog accessible from the Help menu to view RELEASE_NOTES, LICENSE, and THIRD_PARTY_LICENSES documents directly within the application
- **Manual Updates**: Updated the HTML manual with the latest features and improvements

## Bug Fixes

- **Evaluation Bar Updates**: Fixed several bugs where the evaluation bar would not correctly update or show a wrong evaluation after navigating moves, especially in mating positions.
- **PGN Formatting**: Fixed multiple bugs in PGN pane formatting logic and PGN formatter that could cause incorrect formatting or display issues
- **Misc UI Fixes**: Fixed several minor UI issues, especially concerning message-dialogs.

---

# CARA v2.5.8 - Bug Fixes and User Experience Improvements

**Release Date:** 16.02.2026

This release fixes several bugs including an error pattern percentage calculation issue, addresses a macOS specific crash when closing the application while the evaluation bar is shown or a manual analysis is running, improves default engine thread settings, uses better AI provider settings handling. The "No Engine Configured" message box now contains a link to the respective chapter in the HTML manual for better new user experience. 

## Bug Fixes

- **Error Pattern Percentage Calculation**: Fixed bug where error pattern percentage values were incorrectly calculated, leading to displayed percentages that were too high. 
- **macOS Application Crash**: Fixed a crash that could occur on macOS when closing the application with the evaluation bar or manual analysis active. The application now properly synchronizes cleanup of engine threads and processes before shutdown
- **macOS Application Crash**: Fixed another macOS-specific crash which occurred when using the macOS Application Bundle and then opening the AI Model Settings Dialog.

## Enhancements

- **Default Engine Thread Settings**: Implemented better, more sensible default thread settings when adding new UCI engines. Default thread counts are now calculated using (customizable) formulas based on CPU count, reserving cores for UI responsiveness and providing appropriate defaults for game analysis, evaluation, and manual analysis tasks
- **AI Model Discovery**: Removed redundant AI discovered models cache and improved AI settings user experience for discovering and configuring AI models
- **Help Links in Error Messages**: Added helpful links to the HTML manual in "No Engine configured" message boxes, improving the experience for new users by providing direct access to relevant documentation sections

---

# CARA v2.5.7 - Maintenance Release

**Release Date:** 14.02.2026

This release addresses a UI lockup during bulk operations, fixes player stats dropdown behaviour for names with whitespace, and improves accuracy percentage calculations.

## Bug Fixes

- **Bulk Cleanup UI Lockup**: Fixed UI lockup issue which could occur during PGN bulk cleanup operations
- **Player Stats Dropdown**: Fixed issue with player stats dropdown omitting player names containing a leading or trailing whitespace character

## Enhancements

- **Accuracy Percentages**: Improved best_move_percentage and top3_move_percentage calculation logic. Since CARA differentiates between book moves and best moves, previously these calculations used best moves (excluding book moves) as the numerator but total moves (including book moves) as the denominator. As a result, when a player followed known opening theory, values could be lower than expected. The new calculation uses non_book_moves as the denominator so the values better match user expectations.

---

# CARA v2.5.6 - Maintenance Release

**Release Date:** 31.01.2026

This release contains a number of different improvements:

## New Features

- **SelDepth Columns**: Added "White SelDepth" and "Black SelDepth" to the available Moves List columns for game analysis; If the engine does not report a SelDepth value, the Depth value is used instead
- **Help Menu Links**: Added links to the CARA YouTube Video Tutorials and GitHub Repository to the Help menu
- **Highlight Annotated Moves**: New toggle "Annotations → Highlight annotated moves in moves list" to highlight moves that have (CARA-)annotations (see Annotation-feature) in the moves list using the dominant annotation color

## Enhancements

- **ELO Estimate Formula**: Updated default ELO estimate formula and examples in config.json. **Big Thanks to Eric Bonneau** from the HIARCS Chess forums (https://hiarcs.net/forums) for his research on this topic and providing the updated default and example formulas
- **Annotation Text DPI Scaling**: Annotation text on the board now uses DPI font scaling so it matches other UI text-scaling on varying dpi settings.
- **Annotation Text Size**: Increased overall annotation text font size (about 1.5–2×) for better readability; the size slider still controls relative size

## Bug Fixes

- **Bulk Analysis & Game Summary**: Fixed issue where the Game Summary tab remained unavailable after a bulk analysis operation completed, even when the active game had been analyzed; the active game's analyzed state is now properly refreshed when bulk analysis finishes

---

# CARA v2.5.5 - Logging System, UI Improvements & Bug Fixes

**Release Date:** 15.01.2026

This release introduces a logging system with enhanced debug capabilities, UI improvements including a new NAG display format toggle, and minor bug fixes and code quality improvements.

## New Features

- **NAG Display Format Toggle**: Added menu option "PGN → Display NAG move assessments as..." to toggle between displaying NAGs as symbols (??, ?, ?! ..) or as text descriptions. The setting is persisted in user_settings.json and can now be changed at runtime without editing config.json.

## Enhancements

### Game Analysis
- **NPS Display**: Added Nodes Per Second (NPS) metric to game analysis progress updates for both single and bulk game analysis, displayed in status messages when available
- **Engine Validation**: Improved engine validation and persistence business logic to reduce redundant file I/O operations when adding engines

### Logging
- **Logging System**: Introduced a configurable logging system with support for both console and file output. Console logging is available for manual installations when running from the console, while file logging is available for both manual installations and app bundles. Both logging methods support independent log level configuration (DEBUG, INFO, WARNING, ERROR)
- **File Logging Features**: File logging includes automatic log rotation based on file size, configurable backup retention, and timestamped log files. Log files are stored alongside user settings and engine parameters, with platform-specific location handling for app bundles

### User Interface
- **Player Statistics**: Improved Player Statistics UX with None-option to prevent unwanted statistics calculation
- **Bulk Operations**: Significant performance improvement to bulk tag replacement with larger PGN databases by implementing a metadata cache during loading
- **Metadata Editing**: Improved performance when editing metadata tag values through refactored MetaDataController

## Bug Fixes

- **Thread Management**: Fixed potential crashes related to thread cleanup and deletion in game analysis, evaluation, and manual analysis engines by ensuring proper thread termination before cleanup
- **Player Stats View**: Fixed update issue of the player stats view and multiple unnecessary calls to get_active_database
- **Player Stats Signals**: Fixed missing signal update when clicking on the View-buttons in the player stats error-pattern lines
- **Annotation View**: Fixed Annotation Detail view resizing issues

## Code Quality

### Refactoring
- Refactored multiple dialogs and views by moving business logic to dedicated controller classes, improving code organization and maintainability

## Documentation

- Added logging settings documentation to user manual
- Updated manual to document new NAG display format toggle menu option

---

# CARA v2.5.4 - Game Analysis Improvements and UI Enhancements

**Release Date:** 11.01.2026

This release focuses on additional improvements and bug fixes of the bulk analysis function and the game analysis performance in general, along with some smaller UI enhancements and a new function to check for new versions.

## New Features

- **Version Check**: Added "Check for Updates..." menu item in the Help menu to check if a newer version of CARA is available

## Enhancements

### Game Analysis
- **Improved Analysis Performance**: Improved move processing logic to reduce additional analysis queries for determining before-the-move/best move values, by caching  analysis results from previous ply analysis, significantly improving performance when analyzing games
- **Enhanced Single Game Analysis Status Display**: Game analysis status now includes additional information: Average depth, Average selective depth and Move time parameter
- **UI Improvements**: Small improvements to engine settings dialog, disabling settings which are not applicable for a specific engine task, changed the movetime label in the Bulk Analysis dialog from "Time per Move" to "Move Time (ply)" to better reflect the meaning of the setting.

### User Interface
- **File Menu Reordering**: Minor reeorganization of menu items in the File menu for improved UX.
- **Menu Item Naming**: Renamed "Close All Databases" to "Close All PGN Databases" for consistency with other menu items

## Bug Fixes

- **Bulk Analysis Timeout Handling**: Fixed timeout handling during bulk analysis operations
- **Game Analysis Caching**: Fixed caching issue that could occur during game analysis

## Configuration

- **Config Cleanup**: Removed obsolete settings from config.json

## Documentation

- **Manual Updates**: Updated the HTML manual to reflect the new File menu structure and include the "Check for Updates" menu item.

---

# CARA v2.5.3 - PGN Handling Improvements and Performance Enhancements

**Release Date:** 09.01.2026

This release focuses on significant improvements to PGN file handling, including better encoding support, fixed-width formatting fixes, and character cleanup. It also includes performance enhancements through parallel processing for various database operations and several bug fixes.

## New Features

- **Close All Databases**: New menu option to close all open PGN databases at once
- **Parallel Game Parsing**: Parallel processing for game parsing when opening PGN database files, significantly reducing load times for large databases and when opening multiple files simultaneously
- **Parallel Bulk Operations**: Parallel processing for bulk tag replacement, bulk add/remove tags, and bulk cleaning operations
- **Parallel Player Statistics Processing**: Parallel processing for player statistics calculations, improving calculation speed

## Enhancements

### PGN Handling
- **Consistent PGN Export Formatting**: PGN files are now properly formatted on export according to config.json settings, with correct fixed-width line wrapping that works consistently across Windows and macOS
- **Improved Encoding Detection**: Enhanced loading of non-UTF-8 encoded PGN files with better character encoding detection and handling
- **PGN Display-Formatting Improvements**: Improved PGN formatting in the PGN pane, including better display of NAG (Numeric Annotation Glyph) move assessment symbols
- **Pattern-Based Game Boundary Detection**: Implemented faster pattern-based game boundary detection during loading of PGN files, significantly improving load times for large files
- **PGN Import Character Cleanup**: Automatically remove Unicode Private Use Area (PUA) characters from PGN files during import to prevent display issues with ChessBase font characters

## Bug Fixes
- **PGN Database Loading**: Fixed issue where some games were not correctly loaded from PGN databases
- **PGN Formatting and Removal**: Fixed several issues with PGN formatting and removal options
- **Game Sorting on Save**: Fixed reverse-order issue when saving games to a PGN file
- **Window Resizing**: Fixed window resizing issue with bulk replace dialog on Windows app bundle installs

## Documentation

- **Manual Updates**: Updated the Advanced section in the manual with comprehensive documentation for:
  - PGN import settings (strip PUA characters)
  - PGN display formatting customization (colors, NAGs as symbols/text, annotations)

---

# CARA v2.5.2 - Bulk Analysis Improvements and Enhanced Formula Support

**Release Date:** 07.01.2026

This release includes major improvements to the bulk analysis feature, enhanced custom formula support with phase-specific accuracy calculations, manual analysis miniature board scaling, and various bug fixes and UI improvements.

## New Features

- **Bulk Analysis Parallel Games Control**: Added a new spinbox in the bulk analysis dialog to allow users to set the number of parallel games, providing better control over resource utilization
- **Phase-Specific Accuracy Formulas**: Introduced separate customizable formulas for opening, middlegame, and endgame phases, allowing users to fine-tune accuracy calculations for each game phase independently
- **Manual Analysis Miniature Board Scaling**: Added optional scaling for the miniature board preview (1x, 1.25x, 1.5x, 1.75x, 2x) with persistent settings across sessions

## Enhancements

### Bulk Analysis
- **UI Layout Improvements**: Reorganized bulk analysis dialog layout for better usability
- **Dynamic UI Control**: Parallel games spinbox automatically limits to the number of selected games when "Selected games only" is enabled
- **Architecture Refactoring**: Moved bulk analysis coordination logic to a dedicated `BulkAnalysisController`, improving code organization and maintainability
- **Consistent Styling**: All spinboxes now use the same fixed width from configuration

### Custom Formula Support
- **Extended Variable Access**: 
  - Phase-specific formulas have access to phase-specific move counts and CPLs (`opening_moves`, `middlegame_moves`, `endgame_moves`, `average_cpl_opening`, `average_cpl_middlegame`, `average_cpl_endgame`)
  - All formulas have access to overall game statistics with `_overall` suffix variables (e.g., `blunders_overall`, `total_moves_overall`)
- **Additional Functions**: Made `abs()`, `int()`, and `not()` functions available in all formulas
- **Removed Hardcoded Clamping**: Formulas now handle their own clamping using `min()` and `max()`, giving users full control
- **Code Refactoring**: Reduced duplication in formula evaluation logic and improved service consistency

## Bug Fixes

- **Windows Console Window Suppression**: Fixed issue where engine processes would open an empty command line window on Windows app bundles (Issue #25)
- **Manual Analysis PV Line Removal**: Fixed crash when using "Remove PV Line" menu item by implementing proper controller methods (Issue #26)
- **Status Bar Progress Percentage**: Fixed black text color issue on Windows and restored percentage display to the right of the progress bar
- **Bulk Tag Complete Dialog**: Fixed black text color for dialog title on Windows
- **Status Panel Text Truncation**: Fixed issue where status panel would grow instead of truncating text when window is too small

## Documentation

- **Updated User Manual**: The HTML manual (section 7.8) has been updated to reflect the extended formula capabilities, including:
  - Phase-specific accuracy formulas with their configuration and available variables
  - New variables available for all formulas (phase-specific CPLs, move counts, and `_overall` suffix variables)
  - Additional functions (`abs()`, `int()`, `not()`) available in all formulas
  - Updated examples demonstrating the use of new variables and functions

---

# CARA v2.5.1 - Engine Service Improvements and Customizable Formulas

**Release Date:** 05.01.2026

This release includes significant improvements to the UCI layer and engine services for better performance and responsiveness, introduces customizable ELO and accuracy calculation formulas, and includes various bug fixes and documentation updates.

## New Features

- **Customizable ELO and Accuracy Formulas**: Users can now customize the formulas used to calculate estimated ELO ratings and accuracy percentages through `config.json`. The formulas support a wide range of variables including move statistics, CPL metrics, error rates, and game results. See the user manual (section 7.8) for details on available variables, functions, and examples.

## Engine and Analysis Service Improvements

- **UCI Layer Refactoring**: Improved and simplified UCI layer implementation for better reliability and maintainability
- **Manual Analysis Service**: 
  - Removed blocking waits during shutdown to improve UI responsiveness
  - Removed optional `psutil` dependency handling for simpler deployment
- **Evaluation Service**: Removed blocking waits during shutdown for better UI responsiveness
- **Bulk Analysis Service**:
  - Improved thread distribution and utilization with dynamic scaling to use all available CPU cores
  - Enhanced cleanup to ensure proper engine thread termination after analysis completion
  - Improved status reporting with dynamic thread information that reflects actual active threads
  - Better cancellation status handling with clear user feedback

## Bug Fixes

- **Bulk Analysis Cleanup**: Fixed issue where engine processes were not always terminated after bulk analysis completion
- **UI Responsiveness**: Fixed UI unresponsiveness during manual analysis and evaluation service shutdown

## Documentation

- **Formula Customization Guide**: Added documentation section (7.8) in the user manual covering customizable ELO and accuracy formulas
- **Engine Implementation Documentation**: Updated technical documentation to reflect UCI layer and engine service improvements
- **Dependency Documentation**: Updated README, THIRD_PARTY_LICENSES, and manual to include `asteval` dependency

---

# CARA v2.5.0 - Cross-Platform UI Improvements and Bug Fixes

**Release Date:** 03.01.2026

This release introduces new features including the ability to copy game analysis and player stats to the clipboard, improves bulk analysis and multi-game import/paste operations, fixes Windows- and macOS-specific issues, enhances UI consistency across platforms, and includes updated documentation.

## Bug Fixes

- **Fixed Database Panel Row Selection Highlighting**: Fixed missing explicit row-highlighting in the database panel when selecting games on Windows systems
- **Windows Row Selection Fix**: Fixed potential issue where rows in the database panel may not be selectable on some Windows configurations
- **macOS Deduplication Dialog Layout**: Fixed the deduplication criteria layout on macOS

## UI Improvements

- **Annotation View Appearance**: Improved appearance of the Annotation view
- **Dialog Layout Standardization**: Further improvements to dialog layouts in order to improve unified cross-platform appearance, including consistent button spacing and layout margins
- **macOS UI Enhancements**: Several UI improvements for macOS

## New Features

- **Copy to Clipboard from Views**: Implemented ability to right-click and copy information from the Game Summary and Player Stats views to the clipboard
- **Bulk Analysis Improvements**: Improved bulk analysis thread utilization and implemented optional limiting
- **Multi-Game Import/Paste**: Improved behaviour when pasting or importing multiple games

## Configuration and Code Improvements

- **Configuration Cleanup**: Removed unused setting `ui.panels.main.board.pieces.miniature_pieces_path` from config.json
- **AI API Endpoints Configuration**: Moved hardcoded AI API endpoints to config.json for easier maintenance

## Documentation

- **Technical Documentation**: Updated and expanded the technical documentation
- **HTML Manual**: Performed some minor improvements to the HTML manual

---

# CARA v2.4.9 - Improved User Settings Persistence and Migration

**Release Date:** 30.12.2025

This minor release improves the handling and migration of user settings persistence and updates default configuration settings.

## User Settings Improvements

- **Enhanced User Settings Persistence**: Improved handling and migration of user settings files, ensuring better reliability when settings are stored in different locations (portable mode vs. user data directory)
- **Template File Support**: Added `user_settings.json.template` file, providing a reference template for default settings that is used when creating a new user settings file

## Configuration Changes

- **Debug Menu Disabled by Default**: The debug menu is now hidden by default in `config.json`. It can be enabled by setting `"show_debug_menu": true` in the configuration file

---

# CARA v2.4.8 - Quality of Life Improvements

**Release Date:** 28.12.2025

This release focuses on quality of life improvements with better visual defaults and minor enhancements.

## Visual Improvements

- **Positional Heatmap Tooltip Enhancements**: Improved tooltip appearance with better spacing, visual separators, enhanced title styling, and full piece names for better readability
- **PGN Pane Scrollbar Styling**: Applied consistent scrollbar styling to the PGN notation pane to match the rest of the application
- **Detail View Color Defaults**: Improved default background colors for detail views for better visual clarity

## User Experience Improvements

- **Engine Configuration Validation**: Added warning messages when users attempt to use engine-dependent features (game analysis, manual analysis, evaluation bar) without having an engine configured

## Code Cleanup

- **Removed Unused Debug Functions**: Cleaned up codebase by removing obsolete debug functions (trajectory debug and brilliant debug toggle) that were no longer needed

---

# CARA v2.4.7 - Visual Appearance Streamlining

**Release Date:** 27.12.2025

This release focuses on streamlining the application's visual appearance and fixing visual inconsistencies across dialogs and UI components.

## Visual Appearance Improvements

- **Unified Control Styling**: Implemented application-wide uniform and centralized styling for the following types of controls:
  - Scrollbars (QScrollArea, QTableWidget, QTableView)
  - Checkboxes (QCheckBox)
  - Comboboxes (QComboBox)
  - Radio Buttons (QRadioButton)
  - Buttons (QPushButton)
  - Text Inputs (QLineEdit)
  - Spin Boxes (QSpinBox, QDoubleSpinBox)
  - Date/Time Editors (QDateEdit, QTimeEdit, QDateTimeEdit)
  - Group Boxes (QGroupBox)
- **Styling Infrastructure**: All styling is centralized through StyleManager for consistent appearance across the entire application. Removed redundant dialog-specific styling definitions. Group boxes now use transparent backgrounds for better visual consistency.
- **Dialog Consistency**: Standardized spacing, margins, and dimensions across dialogs:
  - Fixed annotation preferences dialog spacing and dimensions for better compactness
  - Aligned group box title positioning and padding patterns
  - Reduced visual inconsistencies between different dialogs
- **Detail View Consistency**: Fixed and unified visual appearance issues between different detail views:
  - Standardized styling across all detail panel views (Summary, Metadata, Moves List, Annotations, Manual Analysis, AI Chat, Player Stats)
  - Aligned control appearance and spacing for consistent user experience
  - Fixed visual inconsistencies in fonts, colors, and spacing between views
- **Code Quality**: Improved maintainability by removing hardcoded styling values and consolidating configuration

## Technical Improvements

- **StyleManager Enhancements**: Added unified styling methods for multiple control types, ensuring consistent application of styles throughout the application
- **Configuration Cleanup**: Removed redundant styling property definitions from dialog configurations
- **Visual Refinements**: Adjusted dialog dimensions and spacing values to create a more cohesive user interface

---

# CARA v2.4.6 - macOS Compatibility Update

**Release Date:** 25.12.2025

This release focuses on macOS compatibility improvements, ensuring CARA works seamlessly on macOS systems.

## macOS Compatibility Improvements

- **Cross-platform UI fixes**: Resolved visual styling issues on macOS, including:
  - Fixed tab bar alignment (left-aligned tabs on macOS)
  - Corrected button and label text colors that were overridden by macOS system theme
  - Fixed white backgrounds in scroll areas, combobox dropdowns, and table headers
  - Applied DPI-aware font scaling for consistent text rendering across different display resolutions
  - Fixed splitter handle and tab scroll button colors
  - Resolved menu item visibility issues (About menu, move classification, etc.)
- **Dialog improvements**: Fixed sizing and styling issues in message boxes, confirmation dialogs, and various setup dialogs on macOS
- **Table view fixes**: Corrected white background in table corner buttons and header sections
- **Documentation updates**: Updated user manual with macOS installation instructions and keyboard shortcuts (showing both Windows and macOS equivalents)

## System Requirements Update

- **OS**: Windows 11 (tested), macOS Tahoe 26.2 (tested), Linux (may require some adjustments)

---

# CARA v2.4.5 - Initial Release

**Release Date:** 29.11.2025

Initial public release of CARA (Chess Analysis and Review Application), a desktop application for analyzing and reviewing chess games.

## Features

This release includes:

### Core Features

- **Automatic Game Analysis** with MultiPV engine support, move classification (Good, Inaccuracy, Mistake, Blunder, Brilliancy), and Centipawn Loss (CPL) calculation
- **44 Game Highlight Rules** automatically detecting tactical and positional patterns (pins, forks, skewers, batteries, tactical sequences, and more)
- **Interactive Chessboard** with move arrows, PV visualization, positional heatmap overlay, and extensive customization options
- **Game Summary** providing statistical analysis, phase-by-phase breakdowns, evaluation graphs, and key moments
- **Player Statistics** with aggregated metrics across multiple games, phase-specific analysis, and error pattern detection
- **Manual Analysis** with continuous MultiPV engine analysis and positional plan exploration
- **PGN Database Management** with multi-database support, powerful search, deduplication, and bulk operations
- **Online Import** from Lichess and Chess.com with filtering options
- **Free-form Annotations** with text, arrows, circles, and square highlighting
- **AI Summary** integration with OpenAI and Anthropic models for interactive game discussion
- **Moves List** with 32 available columns and flexible profile management

### Technical Details

- Built with PyQt6 using Model/View/Controller architecture
- Fully customizable UI through configuration files (no hardcoded values)
- Thread-safe background operations with progress tracking
- Extensible rule-based system for highlights and positional analysis
- Support for any UCI-compatible chess engine

## Getting Started

1. Install Python 3.8+ and dependencies: `pip install -r requirements.txt`
2. Configure a UCI-compatible chess engine (Stockfish recommended)
3. Launch: `python cara.py`

For detailed installation instructions and documentation, see the [README](README.md).

## Documentation

- **User Manual**: [Online version](https://pguntermann.github.io/CARA/manual.html) (also accessible from **Help → Open Manual** in the application)

## System Requirements

- **OS**: Windows 11 (tested), macOS Tahoe 26.2 (tested), Linux (may require some adjustments)
- **Python**: 3.8 or higher
- **Screen**: Minimum 1280×1024 pixels recommended
- **Hardware**: Modern multi-core processor recommended

## License

CARA is released under the **GNU General Public License version 3 (GPL-3.0)**.

---

**Copyright (C) 2025 Philipp Guntermann**
