-- SPDX-License-Identifier: GPL-3.0-or-later
local _, ns = ...
local WIDTH, ROW_HEIGHT, VISIBLE_ROWS = 340, 56, 8
local rows = {}
local completion = {}
local frame, editor, scroll, content, itemInput, goalInput, errorText, empty, summary, bankStatus, modeButton, clearAll, collapse, lock

local function label(parent, text, size)
    local font = parent:CreateFontString(nil, "OVERLAY", size or "GameFontHighlightSmall")
    font:SetText(text)
    return font
end

local function button(parent, text, width, onClick)
    local b = CreateFrame("Button", nil, parent, "UIPanelButtonTemplate")
    b:SetSize(width, 22)
    b:SetText(text)
    b:SetScript("OnClick", onClick)
    return b
end

local function input(parent, width, numeric)
    local box = CreateFrame("EditBox", nil, parent, "InputBoxTemplate")
    box:SetSize(width, 22)
    box:SetAutoFocus(false)
    box:SetMaxLetters(numeric and 6 or 512)
    if numeric then box:SetNumeric(true) end
    box:SetScript("OnEscapePressed", function(self) self:ClearFocus() end)
    return box
end

function ns.ApplyPosition()
    frame:ClearAllPoints()
    local p = ns.db.position
    if p then frame:SetPoint(p.point, UIParent, p.relativePoint, p.x, p.y)
    else frame:SetPoint("CENTER", UIParent, "CENTER", 250, 100) end
end

local function openEditor(id)
    ns.db.collapsed = false
    editor:Show()
    local entry = id and ns.Find(id)
    itemInput:SetText(id and tostring(id) or "")
    goalInput:SetText(entry and tostring(entry.goal) or "1")
    errorText:SetText("")
    ns.Render()
    if id then goalInput:SetFocus(); goalInput:HighlightText() else itemInput:SetFocus() end
end

local function save()
    local ok, err = ns.AddItem(itemInput:GetText(), goalInput:GetText())
    if not ok then errorText:SetText(err); return end
    itemInput:ClearFocus(); goalInput:ClearFocus()
    editor:Hide()
    ns.Render()
end

local function receiveItem()
    local kind, id = GetCursorInfo()
    if kind ~= "item" then return end
    openEditor(id)
    ClearCursor()
end

local function linkTrackedItem(id)
    local name, link = ns.ItemInfo(id)
    local insertLink = ChatFrameUtil and ChatFrameUtil.InsertLink or ChatEdit_InsertLink
    local openChat = ChatFrameUtil and ChatFrameUtil.OpenChat or ChatFrame_OpenChat
    if link and insertLink and insertLink(link) then return end

    local auction = AuctionHouseFrame
    local search = auction and auction:IsVisible() and auction.SearchBar
    if search and search:IsVisible() and search.SetSearchText then
        if name then
            search:SetSearchText(name)
            return
        end
    elseif AuctionFrame and AuctionFrame:IsVisible() and BrowseName and BrowseName:IsVisible() then
        if name then
            BrowseName:SetText(name)
            return
        end
    elseif link and openChat then
        openChat(link)
        return
    end

    if not link or not name then
        if C_Item and C_Item.RequestLoadItemDataByID then C_Item.RequestLoadItemDataByID(id) end
        ns.Print("Item details are loading. Shift-click again in a moment.")
    else
        ns.Print("Open chat or Auction House search to use this item.")
    end
end

local function trackRecipe(recipeID, level)
    if not recipeID then
        ns.Print("Select a recipe first.")
        return
    end
    local getSchematic = C_TradeSkillUI and C_TradeSkillUI.GetRecipeSchematic
    local ok, schematic
    if getSchematic then ok, schematic = pcall(getSchematic, recipeID, false, level) end
    if not ok or type(schematic) ~= "table" or type(schematic.reagentSlotSchematics) ~= "table" then
        ns.Print("Recipe details are unavailable. Try opening the recipe again.")
        return
    end

    local basic = Enum and Enum.CraftingReagentType and Enum.CraftingReagentType.Basic or 1
    local totals, order = {}, {}
    for _, slot in ipairs(schematic.reagentSlotSchematics) do
        if slot.required or (slot.required == nil and slot.reagentType == basic) then
            local choices = slot.reagents
            local reagent = choices and #choices == 1 and choices[1]
            local id = reagent and ns.Integer(reagent.itemID, 2147483647)
            if not id then
                ns.Print("This recipe has a required slot without a single item reagent.")
                return
            end
            local quantity = slot.quantityRequired
            for _, variable in ipairs(slot.variableQuantities or {}) do
                if variable.reagent and variable.reagent.itemID == id then quantity = variable.quantity end
            end
            quantity = ns.Integer(quantity, ns.MAX_GOAL)
            if not quantity then
                ns.Print("A required reagent quantity is unavailable.")
                return
            end
            if not totals[id] then order[#order + 1] = id end
            totals[id] = (totals[id] or 0) + quantity
        end
    end

    local goals = {}
    for _, id in ipairs(order) do goals[#goals + 1] = {id=id, quantity=totals[id]} end
    if #goals == 0 then
        ns.Print("No required item reagents found for this recipe.")
        return
    end
    local imported, errorMessage = ItemFarmingToolAPI.ApplyMinimumGoals(goals, true)
    if not imported then
        ns.Print(errorMessage)
        return
    end
    if ns.db.collapsed then
        ns.db.collapsed = false
        ns.Render()
    end
    ns.Print("Reagent goals are ready for one craft.")
end

local function installRecipeButtons()
    local professionButton, linkButton
    local function attachProfessionButton()
        local profession = ProfessionsFrame
        local page = profession and profession.CraftingPage
        local form = page and page.SchematicForm
        if professionButton or not form then return end
        professionButton = button(page, "Track reagents", 122, function()
            local transaction = form.GetTransaction and form:GetTransaction()
            if transaction and transaction.IsRecraft and transaction:IsRecraft() then
                ns.Print("Select the original recipe to track its reagents.")
                return
            end
            local recipe = form.GetRecipeInfo and form:GetRecipeInfo()
            local level = form.GetCurrentRecipeLevel and form:GetCurrentRecipeLevel()
            trackRecipe(recipe and recipe.recipeID, level)
        end)
        if profession.CloseButton then
            professionButton:SetPoint("RIGHT", profession.CloseButton, "LEFT", -8, 0)
        else
            professionButton:SetPoint("TOPRIGHT", page, "TOPRIGHT", -8, -5)
        end
    end

    local watcher = CreateFrame("Frame")
    watcher:RegisterEvent("ADDON_LOADED")
    watcher:RegisterEvent("TRADE_SKILL_SHOW")
    watcher:SetScript("OnEvent", attachProfessionButton)
    attachProfessionButton()

    if not hooksecurefunc or type(SetItemRef) ~= "function" then return end
    hooksecurefunc("SetItemRef", function(link)
        if IsModifiedClick and IsModifiedClick() then return end
        if linkButton then linkButton:Hide(); linkButton.recipeID = nil end
        if (issecretvalue and issecretvalue(link)) or type(link) ~= "string" then return end
        local recipeID = ns.Integer(link:match("^enchant:(%d+)$") or link:match("^enchant:(%d+):"), 2147483647)
        local tooltip = ItemRefTooltip
        if not recipeID or not tooltip or not tooltip:IsShown() then return end
        if not linkButton then
            linkButton = button(tooltip, "Track reagents", 122, function(self) trackRecipe(self.recipeID) end)
            linkButton:SetPoint("TOPRIGHT", tooltip, "BOTTOMRIGHT", 0, -3)
            tooltip:HookScript("OnHide", function()
                linkButton.recipeID = nil
                linkButton:Hide()
            end)
        end
        linkButton.recipeID = recipeID
        linkButton:Show()
    end)
end

local function stopSpark(row)
    if row.sparkAnimation then row.sparkAnimation:Stop(); row.spark:Hide() end
end

local function playSpark(row)
    if not row.spark then
        -- A small native texture and animation group; no timers or per-frame Lua.
        local spark = row.bar:CreateTexture(nil, "OVERLAY")
        spark:SetTexture("Interface\\Cooldown\\star4")
        spark:SetSize(26, 26)
        spark:SetPoint("CENTER", row.bar, "RIGHT", -3, 0)
        spark:SetBlendMode("ADD")
        spark:SetVertexColor(1, 0.85, 0.35)
        local animation = spark:CreateAnimationGroup()
        local brighten = animation:CreateAnimation("Alpha")
        brighten:SetFromAlpha(0)
        brighten:SetToAlpha(1)
        brighten:SetDuration(0.08)
        brighten:SetOrder(1)
        local fade = animation:CreateAnimation("Alpha")
        fade:SetFromAlpha(1)
        fade:SetToAlpha(0)
        fade:SetDuration(0.55)
        fade:SetOrder(2)
        animation:SetScript("OnFinished", function() spark:Hide() end)
        animation:SetScript("OnStop", function() spark:Hide() end)
        row.spark, row.sparkAnimation = spark, animation
    end
    row.sparkAnimation:Stop()
    row.spark:Show()
    row.sparkAnimation:Play()
end

local function makeRow(index)
    local row = CreateFrame("Button", nil, content)
    row:SetSize(302, ROW_HEIGHT - 2)
    row:SetPoint("TOPLEFT", 0, -(index - 1) * ROW_HEIGHT)
    row:RegisterForClicks("LeftButtonUp")
    row.icon = row:CreateTexture(nil, "ARTWORK")
    row.icon:SetSize(28, 28)
    row.icon:SetPoint("LEFT", 2, 2)
    row.icon:SetTexCoord(0.07, 0.93, 0.07, 0.93)
    row.name = label(row, "", "GameFontHighlightSmall")
    row.name:SetPoint("TOPLEFT", 38, -3)
    row.name:SetSize(158, 14)
    row.name:SetJustifyH("LEFT")
    row.count = label(row, "")
    row.count:SetPoint("TOPRIGHT", -24, -3)
    row.bar = CreateFrame("StatusBar", nil, row)
    row.bar:SetSize(236, 5)
    row.bar:SetPoint("TOPLEFT", 38, -21)
    row.bar:SetStatusBarTexture("Interface\\TargetingFrame\\UI-StatusBar")
    row.bar:SetMinMaxValues(0, 1)
    local background = row.bar:CreateTexture(nil, "BACKGROUND")
    background:SetAllPoints()
    background:SetColorTexture(0.15, 0.18, 0.21, 0.9)
    row.detail = label(row, "")
    row.detail:SetPoint("TOPLEFT", 38, -29)
    row.detail:SetTextColor(0.55, 0.62, 0.67)
    row.storage = label(row, "")
    row.storage:SetPoint("TOPLEFT", 38, -42)
    row.storage:SetTextColor(0.55, 0.62, 0.67)
    row.remove = button(row, "x", 20, function() ns.RemoveItem(row.id) end)
    row.remove:SetPoint("TOPRIGHT", 1, 0)
    row:SetScript("OnClick", function()
        if IsShiftKeyDown() then linkTrackedItem(row.id) else openEditor(row.id) end
    end)
    row:SetScript("OnEnter", function(self)
        GameTooltip:SetOwner(self, "ANCHOR_LEFT")
        GameTooltip:SetHyperlink("item:" .. self.id)
        GameTooltip:AddLine("Click to edit goal. x removes this item.", 0.4, 0.85, 0.7)
        GameTooltip:AddLine("Shift-click to link in chat or fill Auction House search.", 0.4, 0.85, 0.7)
        GameTooltip:Show()
    end)
    row:SetScript("OnLeave", function() GameTooltip:Hide() end)
    row:SetScript("OnHide", function() stopSpark(row) end)
    return row
end

function ns.Render()
    if not frame then return end
    local total, complete = #ns.db.items, 0
    local includeBank = ns.db.includeBank
    local nextCompletion = {}
    local visible = not ns.db.hidden and not ns.db.collapsed
    for index, entry in ipairs(ns.db.items) do
        local row = rows[index]
        if not row then row = makeRow(index); rows[index] = row end
        if row.id ~= entry.id then stopSpark(row) end
        row.id = entry.id
        local name, _, _, _, _, _, _, _, _, icon = ns.ItemInfo(entry.id)
        local bag = ns.counts and ns.counts[entry.id] or 0
        local cachedBank = ns.BankCount(entry.id)
        local bank = includeBank and cachedBank or 0
        local unknownBank = includeBank and cachedBank == nil
        local count = bag + (bank or 0)
        local done = count >= entry.goal
        -- Seed a baseline on load or configuration changes. Celebrate only
        -- an inventory transition, never an already-complete target on redraw.
        local previous = completion[entry.id]
        local sameGoal = previous and previous.goal == entry.goal and previous.includeBank == includeBank
        local justReached = sameGoal and not previous.done and done
        nextCompletion[entry.id] = {goal=entry.goal, includeBank=includeBank, done=done}
        if not visible or not sameGoal or not done then stopSpark(row) end
        if done then complete = complete + 1 end
        row.icon:SetTexture(icon or "Interface\\Icons\\INV_Misc_QuestionMark")
        row.name:SetText(name or ("Item #" .. entry.id))
        row.count:SetText(count .. (unknownBank and "+" or "") .. " / " .. entry.goal)
        row.count:SetTextColor(done and 0.4 or 1, done and 0.9 or 0.85, done and 0.65 or 0.5)
        row.bar:SetValue(math.min(count / entry.goal, 1))
        row.bar:SetStatusBarColor(done and 0.3 or 0.25, done and 0.85 or 0.65, done and 0.55 or 0.95)
        row.detail:SetText(done and "Goal reached" or ((unknownBank and "Up to " or "") .. (entry.goal - count) .. " still needed"))
        row.storage:SetText("Bags " .. bag .. (includeBank and ("  |  Bank " .. (unknownBank and "? (visit bank)" or bank)) or ""))
        row:Show()
        if justReached and visible then playSpark(row) end
    end
    completion = nextCompletion
    for index = total + 1, #rows do rows[index]:Hide() end
    summary:SetText(complete .. " / " .. total .. " goals")
    modeButton:SetText(includeBank and "Bags + bank" or "Bags only")
    bankStatus:SetText(not includeBank and "Counting carried bags only" or
        (ns.bankScanPending and "Checking bank; keeping saved counts" or
        (ns.bankOpen and ns.bankScanFailed and "Bank scan failed; saved counts kept" or
        (ns.bankOpen and "Bank open: updating counts" or
        (ns.db.bankUpdatedAt and ("Bank cached: " .. date("%m/%d %H:%M", ns.db.bankUpdatedAt)) or "Visit your bank to check stored items")))))
    collapse:SetText(ns.db.collapsed and "+" or "-")
    lock:SetText(ns.db.locked and "Unlock" or "Lock")
    if ns.db.collapsed then
        editor:Hide(); itemInput:ClearFocus(); goalInput:ClearFocus()
        scroll:Hide(); empty:Hide(); summary:Hide(); bankStatus:Hide(); modeButton:Hide(); clearAll:Hide()
        frame:SetHeight(36)
    else
        local editorHeight = editor:IsShown() and 138 or 0
        local height = math.max(1, math.min(total, VISIBLE_ROWS)) * ROW_HEIGHT
        scroll:ClearAllPoints()
        scroll:SetPoint("TOPLEFT", 12, -40 - editorHeight)
        scroll:SetSize(304, height)
        content:SetHeight(math.max(height, total * ROW_HEIGHT))
        scroll:SetVerticalScroll(math.min(scroll:GetVerticalScroll(), math.max(0, total * ROW_HEIGHT - height)))
        scroll:Show()
        empty:SetShown(total == 0)
        summary:Show()
        bankStatus:Show()
        modeButton:Show()
        clearAll:SetShown(total > 0)
        frame:SetHeight(40 + editorHeight + height + 42)
    end
    frame:SetShown(not ns.db.hidden)
end

function ns.CreateUI()
    frame = CreateFrame("Frame", "ItemFarmingToolFrame", UIParent, "BackdropTemplate")
    ns.frame = frame
    frame:SetSize(WIDTH, 112)
    -- Keep the entire tracker above ordinary addon panels, rather than allowing
    -- their child frames to draw between our backdrop and our item rows.
    frame:SetFrameStrata("HIGH")
    frame:SetToplevel(true)
    frame:SetScript("OnShow", function(self) self:Raise() end)
    frame:SetClampedToScreen(true)
    frame:SetMovable(true)
    frame:EnableMouse(true)
    frame:RegisterForDrag("LeftButton")
    frame:SetBackdrop({bgFile="Interface\\Buttons\\WHITE8X8", edgeFile="Interface\\Buttons\\WHITE8X8", edgeSize=1})
    frame:SetBackdropColor(0.035, 0.05, 0.065, 1)
    frame:SetBackdropBorderColor(0.18, 0.3, 0.34, 1)
    frame:SetScript("OnDragStart", function(self) if not ns.db.locked then self:StartMoving() end end)
    frame:SetScript("OnDragStop", function(self)
        self:StopMovingOrSizing()
        local point, _, relativePoint, x, y = self:GetPoint()
        ns.db.position = {point=point, relativePoint=relativePoint, x=x, y=y}
    end)
    frame:SetScript("OnReceiveDrag", receiveItem)
    frame:SetScript("OnHide", function()
        frame:StopMovingOrSizing()
        itemInput:ClearFocus(); goalInput:ClearFocus()
    end)
    local title = label(frame, "Item Farming", "GameFontNormal")
    title:SetPoint("TOPLEFT", 12, -12)
    title:SetTextColor(0.4, 0.85, 0.7)
    local close = button(frame, "x", 22, function() ns.db.hidden = true; ns.Render() end)
    close:SetPoint("TOPRIGHT", -6, -7)
    collapse = button(frame, "-", 22, function() ns.db.collapsed = not ns.db.collapsed; ns.Render() end)
    collapse:SetPoint("RIGHT", close, "LEFT", -2, 0)
    local add = button(frame, "Add", 40, function()
        if editor:IsShown() then editor:Hide(); itemInput:ClearFocus(); goalInput:ClearFocus(); ns.Render()
        else openEditor() end
    end)
    add:SetPoint("RIGHT", collapse, "LEFT", -2, 0)
    lock = button(frame, "Lock", 52, function() ns.db.locked = not ns.db.locked; ns.Render() end)
    lock:SetPoint("RIGHT", add, "LEFT", -2, 0)
    editor = CreateFrame("Frame", nil, frame)
    editor:SetPoint("TOPLEFT", 12, -40)
    editor:SetSize(316, 134)
    local itemLabel = label(editor, "Item ID, link or exact name")
    itemLabel:SetPoint("TOPLEFT", 2, 0)
    itemInput = input(editor, 298)
    itemInput:SetPoint("TOPLEFT", 6, -19)
    itemInput:SetScript("OnReceiveDrag", receiveItem)
    itemInput:SetScript("OnMouseDown", function() if GetCursorInfo() == "item" then receiveItem() end end)
    local goalLabel = label(editor, "Goal")
    goalLabel:SetPoint("TOPLEFT", 2, -51)
    goalInput = input(editor, 82, true)
    goalInput:SetPoint("TOPLEFT", 42, -46)
    goalInput:SetText("1")
    goalInput:SetScript("OnEnterPressed", save)
    itemInput:SetScript("OnEnterPressed", function() goalInput:SetFocus(); goalInput:HighlightText() end)
    itemInput:SetScript("OnTabPressed", function() goalInput:SetFocus(); goalInput:HighlightText() end)
    goalInput:SetScript("OnTabPressed", function() itemInput:SetFocus() end)
    local saveButton = button(editor, "Save goal", 86, save)
    saveButton:SetPoint("TOPLEFT", 142, -46)
    local cancel = button(editor, "Cancel", 68, function()
        editor:Hide(); itemInput:ClearFocus(); goalInput:ClearFocus(); ns.Render()
    end)
    cancel:SetPoint("LEFT", saveButton, "RIGHT", 6, 0)
    local hint = label(editor, "Drop an item here, or focus the item field and Shift-click.")
    hint:SetPoint("TOPLEFT", 2, -77)
    hint:SetWidth(310)
    hint:SetJustifyH("LEFT")
    hint:SetTextColor(0.55, 0.62, 0.67)
    errorText = label(editor, "")
    errorText:SetPoint("TOPLEFT", 2, -98)
    errorText:SetSize(310, 32)
    errorText:SetJustifyH("LEFT")
    errorText:SetJustifyV("TOP")
    errorText:SetTextColor(1, 0.4, 0.35)
    editor:Hide()
    scroll = CreateFrame("ScrollFrame", nil, frame, "UIPanelScrollFrameTemplate")
    content = CreateFrame("Frame", nil, scroll)
    content:SetSize(302, ROW_HEIGHT)
    scroll:SetScrollChild(content)
    scroll:EnableMouseWheel(true)
    scroll:SetScript("OnMouseWheel", function(self, delta)
        self:SetVerticalScroll(math.max(0, math.min(self:GetVerticalScroll() - delta * ROW_HEIGHT,
            math.max(0, content:GetHeight() - self:GetHeight()))))
    end)
    empty = label(content, "No items yet. Click Add or drop an item here.")
    empty:SetPoint("TOPLEFT", 2, -14)
    summary = label(frame, "")
    summary:SetPoint("BOTTOMLEFT", 12, 24)
    summary:SetTextColor(0.55, 0.62, 0.67)
    modeButton = button(frame, "", 104, function()
        ns.db.includeBank = not ns.db.includeBank
        ns.Render()
    end)
    modeButton:SetPoint("BOTTOMRIGHT", -12, 19)
    modeButton:SetScript("OnEnter", function(self)
        GameTooltip:SetOwner(self, "ANCHOR_LEFT")
        GameTooltip:AddLine("Click to switch Bags only / Bags + bank.", 0.4, 0.85, 0.7)
        GameTooltip:Show()
    end)
    modeButton:SetScript("OnLeave", function() GameTooltip:Hide() end)
    ns.modeButton = modeButton
    clearAll = button(frame, "Clear all", 64, function()
        editor:Hide(); itemInput:ClearFocus(); goalInput:ClearFocus()
        ns.ClearItems()
    end)
    clearAll:SetPoint("RIGHT", modeButton, "LEFT", -8, 0)
    clearAll:SetScript("OnEnter", function(self)
        GameTooltip:SetOwner(self, "ANCHOR_LEFT")
        GameTooltip:AddLine("Remove all tracked goals. Saved bank counts are kept.", 0.4, 0.85, 0.7)
        GameTooltip:Show()
    end)
    clearAll:SetScript("OnLeave", function() GameTooltip:Hide() end)
    ns.clearAllButton = clearAll
    bankStatus = label(frame, "")
    bankStatus:SetPoint("BOTTOMLEFT", 12, 9)
    bankStatus:SetTextColor(0.55, 0.62, 0.67)
    if hooksecurefunc and type(HandleModifiedItemClick) == "function" then
        hooksecurefunc("HandleModifiedItemClick", function(link)
            if editor:IsShown() and itemInput:HasFocus() and IsShiftKeyDown() and ns.ResolveItem(link) then
                itemInput:SetText(link); errorText:SetText("")
            end
        end)
    end
    ns.editor, ns.itemInput, ns.goalInput = editor, itemInput, goalInput
    ns.ApplyPosition()
    installRecipeButtons()
end
