"""Lua 5.1 integration tests for the actual addon files and UI callbacks."""
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / '.tools'))
# Permit the existing workspace's local test runtime without bundling it in releases.
sys.path.append(str(ROOT.parent / '.tools'))
from lupa.lua51 import LuaRuntime


class AddonTests(unittest.TestCase):
    def setUp(self):
        self.start_session()

    def start_session(self, saved=None):
        self.lua = LuaRuntime(unpack_returned_tuples=True)
        self.lua.execute((ROOT / 'tests/wow_mock.lua').read_text())
        if saved:
            self.lua.execute(saved)
        self.ns = self.lua.table()
        self.lua.globals().ns = self.ns
        for name in ['Core.lua', 'UI.lua']:
            self.lua.execute((ROOT / 'ItemFarmingTool' / name).read_text(), 'ItemFarmingTool', self.ns)
        self.check("Fire('ADDON_LOADED','ItemFarmingTool'); Fire('PLAYER_LOGIN')")

    def check(self, code):
        self.lua.execute(code)

    def save_session(self):
        # Exercise WoW's persisted Lua-table format, not an in-memory ns.db reset.
        return self.lua.eval('''function()
            local function encode(value)
                if type(value)=='table' then
                    local entries={}
                    for key,item in pairs(value) do
                        entries[#entries+1]='['..encode(key)..']='..encode(item)..','
                    end
                    return '{'..table.concat(entries)..'}'
                elseif type(value)=='string' then return string.format('%q',value)
                else return tostring(value) end
            end
            return 'ItemFarmingToolDB = '..encode(ItemFarmingToolDB)
        end''')()

    def test_multiple_items_bag_only_and_reagent_bag(self):
        self.check('''
            bags[0]={{itemID=2589,stackCount=12},{itemID=2589,stackCount=8}}
            bags[2]={{itemID=2770,stackCount=7}}
            bags[5]={{itemID=2770,stackCount=3}}
            bags[-1]={{itemID=2589,stackCount=999}}
            bags[6]={{itemID=2589,stackCount=999}}
            assert(ns.AddItem('2589',20)); assert(ns.AddItem('2770',15))
            assert(ns.counts[2589]==20 and ns.counts[2770]==10)
            assert(ns.frame:IsShown())
        ''')

    def test_tracker_layers_as_one_opaque_window_and_raises_on_reopen(self):
        self.check('''
            local other=CreateFrame('Frame',nil,UIParent)
            other:SetFrameStrata('MEDIUM')
            ns.AddItem('2589',20)
            ns.AddItem('2770',10)
            assert(ns.frame:GetFrameStrata()=='HIGH' and ns.frame.toplevel)
            assert(ns.frame.backdropColor[4]==1)
            for _,f in ipairs(frames) do
                local parent=f.parent
                while parent and parent~=ns.frame do parent=parent.parent end
                if parent==ns.frame and f.kind~='Texture' and f.kind~='FontString' then
                    assert(f:GetFrameStrata()=='HIGH','Tracker controls left their parent window layer')
                end
            end
            ns.db.locked=true
            ns.Command('hide')
            local raised=ns.frame.raises or 0
            ns.Command('show')
            assert(ns.frame.raises==raised+1 and ns.db.locked)
            assert(other:GetFrameStrata()=='MEDIUM' and not other.raises)
            ns.db.collapsed=true; ns.Render()
            assert(ns.frame:GetFrameStrata()=='HIGH' and ns.frame.backdropColor[4]==1)
        ''')

    def test_inventory_events_decrease_and_batch(self):
        self.check('''
            bags[0]={{itemID=2589,stackCount=20}}
            ns.AddItem('2589',20)
            scans=0
            bags[0][1].stackCount=4
            Fire('BAG_UPDATE',0); Fire('BAG_UPDATE_DELAYED'); Fire('BAG_UPDATE',1)
            assert(#timers==1 and ns.counts[2589]==20)
            Tick(); assert(ns.counts[2589]==4 and scans==1)
            bags[0]={}; Fire('BAG_UPDATE_DELAYED'); Tick()
            assert(ns.counts[2589]==nil)
        ''')

    def test_legacy_bag_api(self):
        self.check('''
            C_Container=nil; Enum=nil
            GetContainerNumSlots=function(bag) return bag==0 and 2 or 0 end
            GetContainerItemInfo=function(bag,slot)
                if slot==1 then return 1,5,false,1,false,false,'|Hitem:2589|h[Linen]|h' end
                return 1,2,false,1,false,false,nil,false,false,2589
            end
            ns.AddItem('2589',10); assert(ns.counts[2589]==7)
        ''')

    def test_ids_links_names_and_duplicate_goals(self):
        self.check('''
            itemData[2589]={name='Linen Cloth',icon=123}
            assert(ns.AddItem('Linen Cloth',20))
            assert(ns.AddItem('|cffffffff|Hitem:2589:0|h[Linen Cloth]|h|r',30))
            assert(#ns.db.items==1 and ns.db.items[1].goal==30)
            assert(ns.AddItem(' item:2770 ',12)); assert(#ns.db.items==2)
            assert(not ns.AddItem('unknown name',5))
        ''')

    def test_invalid_input_does_not_mutate_goals(self):
        self.check('''
            for _,goal in ipairs({'',0,-1,1.5,'abc',1000000,math.huge,0/0}) do
                assert(not ns.AddItem('2589',goal))
            end
            for _,id in ipairs({'',0,-1,'1.5','not an item','2147483648'}) do
                assert(not ns.AddItem(tostring(id),5))
            end
            assert(not ns.AddItem(nil,5)); assert(#ns.db.items==0)
        ''')

    def test_uncached_item_data_is_refreshed(self):
        self.check('''
            ns.AddItem('2589',20); assert(requestedItem==2589)
            itemData[2589]={name='Linen Cloth',icon=123}
            Fire('GET_ITEM_INFO_RECEIVED',999); assert(#timers==0)
            Fire('GET_ITEM_INFO_RECEIVED',2589,true); Tick()
            local found=false
            for _,f in ipairs(frames) do if f.text=='Linen Cloth' then found=true end end
            assert(found)
        ''')

    def test_restore_saved_data_and_sanitize(self):
        self.check('''
            ns.db=nil
            ItemFarmingToolDB={items={{id=2589,goal=20},{id=2589,goal=50},false,
                {id=-1,goal=2},{id=2770,goal=0},{id='2770',goal='10'}},
                hidden=true,locked=true,collapsed=true,position={point='evil',x=0,y=0}}
            ns.LoadSettings()
            assert(#ns.db.items==2 and ns.db.items[1].goal==20)
            assert(ns.db.items[2].id==2770 and ns.db.position==nil)
            assert(ns.db.hidden and ns.db.locked and ns.db.collapsed)
        ''')

    def test_item_limit_allows_editing_existing_target(self):
        self.check('''
            for i=1,100 do assert(ns.AddItem(tostring(i),10)) end
            assert(not ns.AddItem('101',10))
            assert(ns.AddItem('1',50) and #ns.db.items==100)
            ns.RemoveItem(50); assert(ns.AddItem('101',10))
        ''')

    def test_public_batch_preserves_higher_goals_and_refreshes_once(self):
        self.check('''
            assert(ns.AddItem('2589',40))
            assert(ns.AddItem('2770',1))
            assert(ns.AddItem('2996',20))
            ns.Command('hide')
            local api = ItemFarmingToolAPI
            local snapshot = api.GetTrackedGoals()
            snapshot[2589] = 1
            assert(api.GetTrackedGoals()[2589] == 40)

            local refreshes = 0
            local refresh = ns.Refresh
            ns.Refresh = function()
                refreshes = refreshes + 1
                refresh()
            end
            local goals = {{id=2589,quantity=10},{id=2770,quantity=5},
                {id=3371,quantity=3},{id=3371,quantity=7}}
            assert(api.ApplyMinimumGoals(goals,true))
            assert(refreshes == 1 and ns.frame:IsShown())
            assert(ns.Find(2589).goal == 40 and ns.Find(2996).goal == 20)
            assert(ns.Find(2770).goal == 5 and ns.Find(3371).goal == 7)
            assert(#ns.db.items == 4)
            assert(api.ApplyMinimumGoals(goals,true) and refreshes == 1 and #ns.db.items == 4)
        ''')

    def test_public_batch_rejects_invalid_and_overcapacity_goals_atomically(self):
        self.check('''
            for id = 1, 99 do assert(ns.AddItem(tostring(id),10)) end
            ns.Command('hide')
            local api = ItemFarmingToolAPI
            local refreshes = 0
            ns.Refresh = function() refreshes = refreshes + 1 end
            local raiseExisting = {id=1,quantity=20}
            local addNew = {id=100,quantity=20}
            local ok, reason = api.ApplyMinimumGoals({raiseExisting,addNew,{id=101,quantity=20}},true)
            assert(not ok and reason:find('100 items'))
            for _, invalid in ipairs({{quantity=2},{id=2147483648,quantity=2},
                    {id=100,quantity=1000000},{id=100,quantity=2.5},{id=100,quantity='2'}}) do
                assert(not api.ApplyMinimumGoals({raiseExisting,addNew,invalid},true))
            end
            assert(not api.ApplyMinimumGoals({[1]=raiseExisting,[3]=addNew},true))
            assert(not api.ApplyMinimumGoals({raiseExisting,extra=addNew},true))
            assert(not api.ApplyMinimumGoals({raiseExisting,addNew},'show'))
            assert(ns.Find(1).goal == 10 and #ns.db.items == 99)
            assert(refreshes == 0 and not ns.frame:IsShown())
            assert(api.ApplyMinimumGoals({raiseExisting,addNew,addNew}))
            assert(refreshes == 1 and ns.Find(1).goal == 20 and #ns.db.items == 100)
            assert(not ns.frame:IsShown())
        ''')

    def test_commands_and_visibility(self):
        self.check('''
            assert(SLASH_ITEMFARMINGTOOL1=='/ift')
            ns.Command('add Linen Cloth 20'); assert(#ns.db.items==0)
            itemData[2589]={name='Linen Cloth'}
            ns.Command('add Linen Cloth 20'); assert(ns.Find(2589).goal==20)
            ns.Command('hide'); assert(not ns.frame:IsShown())
            ns.Command(''); assert(ns.frame:IsShown())
            ns.Command('lock'); assert(ns.db.locked)
            ns.Command('unlock'); assert(not ns.db.locked)
            ns.Command('remove 2589'); assert(#ns.db.items==0)
            ns.Command('help'); assert(#messages>=2)
        ''')

    def test_progress_labels_completion_and_regression(self):
        self.check('''
            bags[0]={{itemID=2589,stackCount=25}}; ns.AddItem('2589',20)
            local row
            for _,f in ipairs(frames) do if f.id==2589 and f.bar then row=f end end
            assert(row.bar.value==1 and row.count.text=='25+ / 20')
            assert(row.detail.text=='Goal reached')
            bags[0][1].stackCount=3; Fire('BAG_UPDATE_DELAYED'); Tick()
            assert(row.bar.value==0.15 and row.detail.text=='Up to 17 still needed')
        ''')

    def test_edit_goal_and_remove_pooled_rows(self):
        self.check('''
            ns.AddItem('2589',20); ns.AddItem('2770',10)
            local row
            for _,f in ipairs(frames) do if f.id==2589 and f.bar then row=f end end
            row.scripts.OnClick(row)
            assert(ns.editor:IsShown() and ns.goalInput:HasFocus())
            ns.goalInput:SetText('50'); ns.goalInput.scripts.OnEnterPressed(ns.goalInput)
            assert(ns.Find(2589).goal==50 and not ns.editor:IsShown())
            row.remove.scripts.OnClick(row.remove)
            assert(not ns.Find(2589) and row.id==2770)
            row.remove.scripts.OnClick(row.remove); assert(#ns.db.items==0)
        ''')

    def test_recipe_chat_link_imports_required_reagents_and_preserves_goals(self):
        self.check('''
            ItemRefTooltip=CreateFrame('GameTooltip',nil,UIParent)
            C_TradeSkillUI={GetRecipeSchematic=function(id, recraft)
                assert(id==2659 and not recraft)
                return {reagentSlotSchematics={
                    {required=true,quantityRequired=2,reagents={{itemID=2840}}},
                    {required=true,quantityRequired=1,reagents={{itemID=2840}}},
                    {required=true,quantityRequired=1,reagents={{itemID=3576}}},
                    {required=false,quantityRequired=9,reagents={{itemID=999}}},
                }}
            end}
            ns.AddItem('2840',10); ns.Command('hide'); ns.db.collapsed=true
            hooks.SetItemRef('enchant:2659')
            local track
            for _,f in ipairs(frames) do if f.parent==ItemRefTooltip and f.text=='Track reagents' then track=f end end
            assert(track and track:IsShown() and not ns.Find(3576))
            track.scripts.OnClick(track)
            assert(ns.Find(2840).goal==10 and ns.Find(3576).goal==1 and not ns.Find(999))
            assert(ns.frame:IsShown() and not ns.db.collapsed)
            hooks.SetItemRef('item:2840')
            assert(not track:IsShown() and not track.recipeID)
            hooks.SetItemRef('enchant:2659')
            ItemRefTooltip:Hide(); ItemRefTooltip:Show()
            assert(not track:IsShown() and not track.recipeID)
        ''')

    def test_profession_selection_imports_current_recipe_and_sums_reagents(self):
        self.check('''
            ProfessionsFrame=CreateFrame('Frame',nil,UIParent)
            local page=CreateFrame('Frame',nil,ProfessionsFrame)
            ProfessionsFrame.CraftingPage=page
            page.SchematicForm={GetRecipeInfo=function() return {recipeID=selectedRecipe} end,
                GetCurrentRecipeLevel=function() return 2 end}
            C_TradeSkillUI={GetRecipeSchematic=function(id, recraft, level)
                assert(id==2659 and level==2)
                return {reagentSlotSchematics={
                    {required=true,quantityRequired=2,reagents={{itemID=2840}}},
                    {required=true,quantityRequired=3,reagents={{itemID=2840}}},
                }}
            end}
            Fire('TRADE_SKILL_SHOW')
            local track
            for _,f in ipairs(frames) do if f.parent==page and f.text=='Track reagents' then track=f end end
            assert(track)
            selectedRecipe=2659; track.scripts.OnClick(track)
            assert(ns.Find(2840).goal==5)
            C_TradeSkillUI.GetRecipeSchematic=function()
                return {reagentSlotSchematics={
                    {required=true,quantityRequired=4,reagents={{itemID=3576}}},
                    {required=true,quantityRequired=1,reagents={{itemID=2840},{itemID=2770}}},
                }}
            end
            track.scripts.OnClick(track)
            assert(not ns.Find(3576) and messages[#messages]:find('single item reagent'))
        ''')

    def test_shift_click_tracker_prefers_chat_then_auction_search(self):
        self.check('''
            itemData[2840]={name='Copper Bar',icon=123}
            ns.AddItem('2840',10)
            local row
            for _,f in ipairs(frames) do if f.id==2840 and f.bar then row=f end end
            AuctionHouseFrame=CreateFrame('Frame',nil,UIParent)
            local search=CreateFrame('Frame',nil,AuctionHouseFrame)
            AuctionHouseFrame.SearchBar=search
            search.SetSearchText=search.SetText
            ChatFrameUtil={
                InsertLink=function(link) if chatActive then chatLink=link; return true end end,
                OpenChat=function(link) chatLink=link end,
            }
            shifted=true; chatActive=true
            row.scripts.OnClick(row)
            assert(chatLink:find('item:2840') and search:GetText()=='' and not ns.editor:IsShown())
            chatActive=false; chatLink=nil
            row.scripts.OnClick(row)
            assert(search:GetText()=='Copper Bar' and not chatLink and not ns.editor:IsShown())
            AuctionHouseFrame:Hide()
            row.scripts.OnClick(row)
            assert(chatLink:find('item:2840'))
            shifted=false; row.scripts.OnClick(row)
            assert(ns.editor:IsShown())
        ''')

    def test_drag_item_and_shift_click(self):
        self.check('''
            cursor={'item',2589}; ns.frame.scripts.OnReceiveDrag(ns.frame)
            assert(cursor==nil and ns.itemInput:GetText()=='2589')
            ns.itemInput:SetFocus(); shifted=true
            hooks.HandleModifiedItemClick('|Hitem:2770|h[Copper Ore]|h')
            assert(ns.itemInput:GetText():find('2770'))
            ns.goalInput:SetText('30'); ns.goalInput.scripts.OnEnterPressed(ns.goalInput)
            assert(ns.Find(2770).goal==30)
        ''')

    def test_collapse_lock_position_and_reset(self):
        self.check('''
            local drag=ns.frame.scripts.OnDragStart
            ns.db.locked=true; drag(ns.frame); assert(not ns.frame.moving)
            ns.db.locked=false; drag(ns.frame); assert(ns.frame.moving)
            ns.frame:SetPoint('TOPLEFT',UIParent,'TOPLEFT',150,-100)
            ns.frame.scripts.OnDragStop(ns.frame)
            assert(ns.db.position.x==150 and ns.db.position.y==-100)
            ns.db.collapsed=true; ns.Render(); assert(ns.frame:GetHeight()==36)
            ns.Command('hide'); ns.Command('reset'); assert(ns.frame:IsShown() and ns.db.position==nil)
            ns.db.collapsed=false; ns.Render(); assert(ns.frame:GetHeight()>36)
        ''')

    def test_scrolling_and_removal_clamps_offset(self):
        self.check('''
            for i=1,12 do ns.AddItem(tostring(i),5) end
            local scroll
            for _,f in ipairs(frames) do if f.kind=='ScrollFrame' then scroll=f end end
            scroll.scripts.OnMouseWheel(scroll,-100)
            assert(scroll:GetVerticalScroll()==224)
            for i=1,6 do ns.RemoveItem(i) end
            assert(scroll:GetVerticalScroll()==0)
        ''')

    def test_hidden_tracker_updates_without_polling(self):
        self.check('''
            ns.AddItem('2589',20); ns.Command('hide')
            bags[0]={{itemID=2589,stackCount=9}}
            Fire('BAG_UPDATE_DELAYED'); Tick(); assert(ns.counts[2589]==9)
            ns.Command('show'); assert(ns.frame:IsShown())
            for _,f in ipairs(frames) do assert(not f.scripts.OnUpdate) end
        ''')

    def test_bank_totals_exclude_equipment_and_account_storage(self):
        self.check('''
            bags[0]={{itemID=2589,stackCount=10}}
            bankItems[2589]=25; equippedItems[2589]=2
            reagentBankItems[2589]=5; accountBankItems[2589]=999
            ns.AddItem('2589',40)
            assert(ns.db.bankCounts[2589]==nil)
            Fire('BANKFRAME_OPENED'); Tick()
            assert(ns.db.bankCounts[2589]==30 and ns.counts[2589]==10)
            local row
            for _,f in ipairs(frames) do if f.id==2589 and f.bar then row=f end end
            assert(row.count.text=='40 / 40' and row.detail.text=='Goal reached')
            assert(row.storage.text=='Bags 10  |  Bank 30')
            assert(ns.db.bankUpdatedAt==time())
        ''')

    def test_bank_deposits_and_withdrawals_survive_immediate_close(self):
        self.check('''
            bags[0]={{itemID=2589,stackCount=10}}; bankItems[2589]=20
            ns.AddItem('2589',30); Fire('BANKFRAME_OPENED'); Tick()
            bags[0][1].stackCount=5; bankItems[2589]=25
            Fire('PLAYERBANKSLOTS_CHANGED',1)
            Fire('BANKFRAME_CLOSED'); bankItems[2589]=0; Tick()
            assert(ns.counts[2589]==5 and ns.db.bankCounts[2589]==25)
            bankItems[2589]=25; Fire('BANKFRAME_OPENED'); Tick()
            bags[0][1].stackCount=15; bankItems[2589]=15
            Fire('BAG_UPDATE',0); Fire('BANKFRAME_CLOSED'); Tick()
            assert(ns.counts[2589]+ns.db.bankCounts[2589]==30)
        ''')

    def test_bank_cache_persists_and_closed_bank_is_not_queried(self):
        self.check('''
            ns.AddItem('2589',40); bankItems[2589]=30
            Fire('BANKFRAME_OPENED'); Tick(); Fire('BANKFRAME_CLOSED'); Tick()
            ns.db=nil; ns.LoadSettings()
            assert(ns.db.bankCounts[2589]==30 and ns.db.bankUpdatedAt==time())
            C_Item.GetItemCount=function() error('Closed bank must not be queried') end
            bags[0]={{itemID=2589,stackCount=4}}
            Fire('BAG_UPDATE_DELAYED'); Tick()
            assert(ns.counts[2589]==4 and ns.db.bankCounts[2589]==30)
            ns.AddItem('2770',10); assert(ns.db.bankCounts[2770]==nil)
        ''')

    def test_new_item_at_bank_and_empty_bank_refresh(self):
        self.check('''
            Fire('BANKFRAME_OPENED'); Tick()
            bankItems[2589]=12; ns.AddItem('2589',15)
            assert(ns.db.bankCounts[2589]==12)
            bankItems[2589]=nil; Fire('PLAYERBANKSLOTS_CHANGED',1); Tick()
            assert(ns.BankCount(2589)==0)
            ns.RemoveItem(2589); assert(ns.BankCount(2589)==0)
        ''')

    def test_failed_bank_scan_preserves_cache_and_legacy_containers_supported(self):
        self.check('''
            bankItems[2589]=12
            ns.AddItem('2589',20); Fire('BANKFRAME_OPENED'); Tick()
            assert(ns.BankCount(2589)==12)
            local original=C_Container.GetContainerItemInfo
            C_Container.GetContainerItemInfo=function() error('Unavailable') end
            Fire('PLAYERBANKSLOTS_CHANGED',1); Tick()
            assert(ns.BankCount(2589)==12 and ns.bankScanFailed)
            Enum=nil; C_Bank=nil; C_Container=nil
            GetContainerNumSlots=function(bag) return bag==-1 and 28 or 0 end
            GetContainerItemInfo=function(bag,slot)
                if slot==1 then return 1,10,false,1,false,false,'|Hitem:2589|h[Linen]|h' end
            end
            Fire('PLAYERBANKSLOTS_CHANGED',1); Tick()
            assert(ns.BankCount(2589)==10)
            Fire('PLAYER_ENTERING_WORLD'); Tick(); assert(not ns.bankOpen)
        ''')

    def test_corrupt_bank_cache_is_sanitized(self):
        self.check('''
            ns.db=nil
            ItemFarmingToolDB={items={{id=2589,goal=20},{id=2770,goal=10}},
                bankCounts={[2589]=-1,[2770]=0,[999]=100},bankUpdatedAt=math.huge}
            ns.LoadSettings()
            assert(ns.db.bankCounts[2589]==nil and ns.db.bankCounts[2770]==0)
            assert(ns.db.bankCounts[999]==100 and ns.db.bankUpdatedAt==nil)
        ''')

    def test_counting_mode_button_updates_progress_and_preserves_bank_cache(self):
        self.check('''
            bags[0]={{itemID=2589,stackCount=5}}; bankItems[2589]=15
            ns.AddItem('2589',20); Fire('BANKFRAME_OPENED'); Tick()
            Fire('BANKFRAME_CLOSED'); Tick()
            local row,summary,status
            for _,f in ipairs(frames) do
                if f.id==2589 and f.bar then row=f end
                if f.text=='1 / 1 goals' then summary=f end
                if f.text=='Bank cached: 11/09 12:00' then status=f end
            end
            assert(row.count.text=='20 / 20' and row.bar.value==1)
            assert(ns.modeButton.text=='Bags + bank')
            ns.modeButton.scripts.OnClick(ns.modeButton)
            assert(not ns.db.includeBank and ns.modeButton.text=='Bags only')
            assert(row.count.text=='5 / 20' and row.bar.value==0.25)
            assert(row.detail.text=='15 still needed' and row.storage.text=='Bags 5')
            assert(summary.text=='0 / 1 goals' and status.text=='Counting carried bags only')
            assert(ns.db.bankCounts[2589]==15)
            ns.db=nil; ns.LoadSettings(); ns.Render()
            assert(not ns.db.includeBank and row.count.text=='5 / 20')
            ns.modeButton.scripts.OnClick(ns.modeButton)
            assert(ns.db.includeBank and row.count.text=='20 / 20')
            assert(summary.text=='1 / 1 goals')
        ''')

    def test_bags_only_ignores_unknown_bank_and_keeps_cache_current(self):
        self.check('''
            ns.modeButton.scripts.OnClick(ns.modeButton)
            ns.AddItem('2589',20)
            local row
            for _,f in ipairs(frames) do if f.id==2589 and f.bar then row=f end end
            assert(row.count.text=='0 / 20' and row.detail.text=='20 still needed')
            bankItems[2589]=12; Fire('BANKFRAME_OPENED'); Tick()
            assert(ns.db.bankCounts[2589]==12 and row.count.text=='0 / 20')
            ns.modeButton.scripts.OnClick(ns.modeButton)
            assert(row.count.text=='12 / 20')
            ns.db.collapsed=true; ns.Render(); assert(not ns.modeButton:IsShown())
            ns.db.collapsed=false; ns.Render(); assert(ns.modeButton:IsShown())
        ''')

    def test_completion_spark_plays_once_on_crossing_and_finishes(self):
        self.check('''
            bags[0]={{itemID=2589,stackCount=19}}; ns.AddItem('2589',20)
            local row
            for _,f in ipairs(frames) do if f.id==2589 and f.bar then row=f end end
            assert(not row.sparkAnimation)
            bags[0][1].stackCount=20; Fire('BAG_UPDATE_DELAYED'); Tick()
            assert(row.sparkAnimation.plays==1 and row.spark:IsShown())
            assert(row.sparkAnimation.animations[1].Duration==0.08)
            assert(row.sparkAnimation.animations[2].Duration==0.55)
            ns.Render(); ns.Refresh(); Fire('BAG_UPDATE_DELAYED'); Tick()
            assert(row.sparkAnimation.plays==1)
            row.sparkAnimation:Finish(); assert(not row.spark:IsShown())
            bags[0][1].stackCount=10; ns.Refresh()
            bags[0][1].stackCount=21; ns.Refresh()
            assert(row.sparkAnimation.plays==2)
        ''')

    def test_spark_does_not_replay_for_existing_complete_goals_or_config_edits(self):
        self.check('''
            bags[0]={{itemID=2589,stackCount=20}}; ns.AddItem('2589',20)
            local row
            for _,f in ipairs(frames) do if f.id==2589 and f.bar then row=f end end
            assert(not row.sparkAnimation)
            ns.Render(); ns.modeButton.scripts.OnClick(ns.modeButton)
            ns.modeButton.scripts.OnClick(ns.modeButton)
            ns.AddItem('2589',10); assert(not row.sparkAnimation)
            ns.AddItem('2589',30); assert(not row.sparkAnimation)
            bags[0][1].stackCount=30; ns.Refresh()
            assert(row.sparkAnimation.plays==1)
            ns.Command('hide'); assert(not row.spark:IsShown())
            ns.Command('show'); assert(row.sparkAnimation.plays==1)
        ''')

    def test_hidden_and_collapsed_completions_do_not_queue_sparks(self):
        self.check('''
            bags[0]={{itemID=2589,stackCount=1}}; ns.AddItem('2589',20)
            local row
            for _,f in ipairs(frames) do if f.id==2589 and f.bar then row=f end end
            ns.Command('hide'); bags[0][1].stackCount=20; ns.Refresh()
            ns.Command('show'); assert(not row.sparkAnimation)
            bags[0][1].stackCount=1; ns.Refresh()
            ns.db.collapsed=true; ns.Render()
            bags[0][1].stackCount=20; ns.Refresh()
            ns.db.collapsed=false; ns.Render(); assert(not row.sparkAnimation)
        ''')

    def test_bank_completion_and_row_reuse_keep_sparks_with_correct_item(self):
        self.check('''
            ns.AddItem('2589',20); ns.AddItem('2770',10)
            local first,second
            for _,f in ipairs(frames) do
                if f.bar and f.id==2589 then first=f end
                if f.bar and f.id==2770 then second=f end
            end
            bankItems[2589]=20; Fire('BANKFRAME_OPENED'); Tick()
            assert(first.sparkAnimation.plays==1 and not second.sparkAnimation)
            ns.RemoveItem(2589)
            assert(first.id==2770 and not first.spark:IsShown())
            assert(first.sparkAnimation.plays==1)
            bankItems[2770]=10; Fire('PLAYERBANKSLOTS_CHANGED',1); Tick()
            assert(first.sparkAnimation.plays==2 and first.spark:IsShown())
            assert(not second:IsShown())
        ''')

    def test_complete_bank_snapshot_survives_disk_reload_and_new_session(self):
        self.check('''
            bankItems[2589]=31; bankItems[2770]=12
            -- Scan everything, even before any farming targets are configured.
            C_Item.GetItemCount=function() return 0 end
            Fire('BANKFRAME_OPENED'); Tick(); Fire('BANKFRAME_CLOSED'); Tick()
            assert(ns.db.bankSnapshotComplete and ns.BankCount(2770)==12)
            ns.AddItem('2589',40); ns.db.locked=true
            ns.modeButton.scripts.OnClick(ns.modeButton)
            Fire('PLAYER_LOGOUT')
        ''')
        with tempfile.TemporaryDirectory() as temporary:
            saved = Path(temporary) / 'ItemFarmingTool.lua'
            saved.write_text(self.save_session(), encoding='utf-8')
            # A new interpreter, fresh addon files/events, and no live bank data.
            self.start_session(saved.read_text(encoding='utf-8'))
            self.check('''
                assert(ns.BankCount(2589)==31 and ns.BankCount(2770)==12)
                assert(ns.BankCount(999)==0 and ns.db.bankUpdatedAt==time())
                assert(ns.Find(2589).goal==40 and ns.db.locked and not ns.db.includeBank)
                ns.AddItem('2770',15); ns.RemoveItem(2589)
                assert(ns.BankCount(2589)==31)
                Fire('PLAYER_ENTERING_WORLD'); Tick()
                ns.modeButton.scripts.OnClick(ns.modeButton)
                assert(ns.db.includeBank)
                local row
                for _,f in ipairs(frames) do if f.id==2770 and f.bar and f:IsShown() then row=f end end
                assert(row.count.text=='12 / 15')
                Fire('PLAYER_LOGOUT')
            ''')
            saved.write_text(self.save_session(), encoding='utf-8')
            self.start_session(saved.read_text(encoding='utf-8'))
            self.check('''
                ns.AddItem('2589',40)
                assert(ns.BankCount(2589)==31 and ns.BankCount(2770)==12)
                assert(ns.Find(2770).goal==15 and ns.db.includeBank)
            ''')

    def test_bank_open_waits_for_data_and_retries_without_erasing_saved_snapshot(self):
        self.check('''
            ns.db.bankCounts={[2589]=31}; ns.db.bankUpdatedAt=100
            bags[6]={} -- Base bank has not loaded its slots yet.
            Fire('BANKFRAME_OPENED')
            assert(ns.BankCount(2589)==31 and ns.db.bankUpdatedAt==100)
            Tick()
            assert(ns.BankCount(2589)==31 and ns.db.bankUpdatedAt==100 and ns.bankScanPending)
            bags[6]=nil; bankItems[2589]=35
            Tick()
            assert(ns.BankCount(2589)==35 and not ns.bankScanPending)
            assert(ns.db.bankUpdatedAt==time())
        ''')

    def test_incomplete_bank_slots_and_inaccessible_bank_preserve_snapshot(self):
        self.check('''
            bankItems[2589]=31; Fire('BANKFRAME_OPENED'); Tick()
            ns.db.bankUpdatedAt=100
            local get=C_Container.GetContainerItemInfo
            C_Container.GetContainerItemInfo=function(bag,slot)
                if bag==6 and slot==1 then return {itemID=2589} end
                return get(bag,slot)
            end
            Fire('PLAYERBANKSLOTS_CHANGED',1); Tick()
            assert(ns.BankCount(2589)==31 and ns.db.bankUpdatedAt==100)
            C_Container.GetContainerItemInfo=get; bankAccessible=false
            bankItems[2589]=0
            Fire('BANK_TABS_CHANGED',Enum.BankType.Character); Tick()
            assert(ns.BankCount(2589)==31 and ns.db.bankUpdatedAt==100)
            bankAccessible=true
            Fire('PLAYERBANKSLOTS_CHANGED',1); Tick()
            assert(ns.BankCount(2589)==0 and ns.db.bankUpdatedAt==time())
        ''')

    def test_forever_bank_tab_nine_is_included_and_account_tabs_excluded(self):
        self.check('''
            purchasedBankTabs={}
            for i=1,9 do purchasedBankTabs[i]={ID=Enum.BagIndex['CharacterBankTab_'..i]} end
            bags[6]={{itemID=2589,stackCount=5}}
            bags[14]={{itemID=2589,stackCount=17},{itemID=2770,stackCount=8}}
            bags[15]={{itemID=2589,stackCount=999}}
            bags[-1]={{itemID=2589,stackCount=999}} -- Forever's keyring, not its bank.
            Fire('BANKFRAME_OPENED'); Tick()
            assert(ns.BankCount(2589)==22 and ns.BankCount(2770)==8)
        ''')

    def test_clear_all_button_preserves_snapshot_settings_and_hides_rows(self):
        self.check('''
            assert(not ns.clearAllButton:IsShown())
            bankItems[2589]=31; bankItems[2770]=12
            Fire('BANKFRAME_OPENED'); Tick(); Fire('BANKFRAME_CLOSED'); Tick()
            ns.AddItem('2589',40); ns.AddItem('2770',15)
            ns.db.locked=true
            ns.db.position={point='CENTER',relativePoint='CENTER',x=15,y=25}
            local stamp=ns.db.bankUpdatedAt
            assert(ns.clearAllButton:IsShown())
            ns.clearAllButton.scripts.OnClick(ns.clearAllButton)
            assert(#ns.db.items==0 and not ns.clearAllButton:IsShown())
            assert(ns.BankCount(2589)==31 and ns.BankCount(2770)==12)
            assert(ns.db.bankUpdatedAt==stamp and ns.db.locked and ns.db.position.x==15)
            for _,f in ipairs(frames) do if f.bar then assert(not f:IsShown()) end end
            ns.AddItem('2589',40); assert(ns.BankCount(2589)==31)
            ns.db.collapsed=true; ns.Render(); assert(not ns.clearAllButton:IsShown())
        ''')

    def test_close_cancels_bank_scan_retries_and_legacy_cache_migrates(self):
        self.check('''
            ns.db=nil
            ItemFarmingToolDB={items={},bankCounts={['2589']=31,[2770]=12},bankUpdatedAt=100}
            ns.LoadSettings()
            assert(ns.BankCount(2589)==31 and ns.BankCount(2770)==12)
            assert(ns.BankCount(999)==nil and not ns.db.bankSnapshotComplete)
            bags[6]={}; Fire('BANKFRAME_OPENED'); Tick()
            Fire('BANKFRAME_CLOSED'); bags[6]=nil; bankItems[2589]=0; Tick()
            assert(ns.BankCount(2589)==31 and ns.db.bankUpdatedAt==100)
            assert(#timers==0)
        ''')


if __name__ == '__main__':
    unittest.main()
