#!/usr/bin/env python3
"""Offline, synthetic-only ceiling for shared menu translation reuse.

No network, user caches, provider content, user IDs, model calls or shared store.
The existing translation and L1 code runs on authored fixtures. A private
in-memory shadow measures what an exact, eligible lookup could avoid.
"""
from __future__ import annotations

from collections import Counter
from copy import deepcopy
from dataclasses import dataclass, replace
from hashlib import sha256
import argparse
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
from tabetai.application import menu_muse_workflow as flow
from tabetai.application.menu_muse_cache import MenuAsset, MenuMuseCache, MenuMuseRequest, TRANSLATABLE_FIELDS
from tabetai.application.menu_muse_scope import source_scope
from tabetai.localization.menu_translation import locale_matches

LOCALES=("en","ja","ko","zh-TW","zh-CN")
MARKETS={"JP":"ja","US":"en","KR":"ko","TW":"zh-TW"}
LOCAL_TTL=100
SHADOW_TTL=60
PROVIDER="synthetic-authored"
# Authored fictional test phrases, not extracted menus. Distinct script
# variants have separate target values. No food claims or dietary advice.
_PHRASES={
    "name":("Fixture seasonal special","試験用季節限定品","시험용 계절 특선","測試季節限定品","测试季节限定品"),
    "pickup_name":("Fixture takeaway special","試験用持ち帰り限定品","시험용 포장 특선","測試外帶限定品","测试外带限定品"),
    "alternate":("Fixture alternate rendering","試験用別表記","시험용 대체 표기","測試替代表述","测试替代表述"),
    "description":("Fixture pan-finished portion","試験用フライパン仕上げ","시험용 팬 마무리","測試平底鍋完成份量","测试平底锅完成份量"),
    "changed_description":("Fixture oven-finished portion","試験用オーブン仕上げ","시험용 오븐 마무리","測試烤箱完成份量","测试烤箱完成份量"),
    "section":("Fixture afternoon selection","試験用午後の品","시험용 오후 선택","測試午間選品","测试午间选品"),
    "other_section":("Fixture evening selection","試験用夜の品","시험용 저녁 선택","測試晚間選品","测试晚间选品"),
    "variant":("Fixture small portion","試験用小サイズ","시험용 작은 양","測試小份","测试小份"),
    "note":("Fixture order one per person","試験用一人一つ注文","시험용 일인 일개 주문","測試每人點一份","测试每人点一份"),
    "option":("Fixture larger cup","試験用大きめカップ","시험용 큰 컵","測試加大杯","测试加大杯"),
    "group":("Fixture size selection","試験用サイズ選択","시험용 크기 선택","測試份量選擇","测试份量选择"),
    "changed_group":("Fixture container selection","試験用容器選択","시험용 용기 선택","測試容器選擇","测试容器选择"),
    "official":("Fixture direct label","試験用公表名称","시험용 제공 명칭","測試原生標示","测试原生标示"),
}
WORDS={key:dict(zip(LOCALES,values)) for key,values in _PHRASES.items()}
# The known-label control is fixed independently of the bundled resolver.
# A resolver or lexicon regression must fail, not be hidden by its own oracle.
FOOD_LABELS={"en":"ramen","ja":"ラーメン","ko":"라멘","zh-TW":"拉麵","zh-CN":"拉面"}
# The broad English hot-pot label collides with a narrower lexical identity.
# Keep a separate negative control; do not treat the collision as a known
# deterministic translation or let it inflate the repeat-reuse cohort.
AMBIGUOUS_FOOD_LABEL="hot pot"
EXCLUDED={"Fixture unresolved text","Fixture bare echo","Fixture explicitly preserved"}


def compact(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(",",":"))


@dataclass(frozen=True)
class Grant:
    identifier: str
    branch: str
    provider: str
    scope: str
    source_locales: frozenset[str]
    target_locales: frozenset[str]
    fields: frozenset[str]
    expires: int
    starts: int=0
    sharing_approved: bool=True
    revoked: bool=False


@dataclass
class Case:
    profile: str
    market: str
    target: str
    source: str
    request: MenuMuseRequest
    attribution: dict
    items: list[dict]
    grant: Grant | None
    channel: str
    official_index: int | None
    alternate_oracle: bool=False


def case_for(profile,market,target,branch,*,source=None,channel="dine-in",daypart="lunch",scope="menu-a",
             section="section",description="description",option_group="group",price="100",grant_mode="active",
             alternate_oracle=False,special=False,many=0,ambiguous_food=False):
    source=source or MARKETS[market]
    origin=f"https://authored-fixture.invalid/{market}/{branch}"
    asset_url=origin+"/"+scope
    identity=flow._identity({"market":market,"provider":PROVIDER,"place":{"id":branch},"url":origin})
    attrs={"provider":PROVIDER,"branch_url":origin,"channel":channel,"label":scope,"menu_scope":"fictional",
           "schedule_groups":[{"type":"fixture","name":daypart,"day":"Monday"}]}
    scoped=source_scope(asset_url,attrs)
    asset=MenuAsset("source",asset_url,sha256(f"fixture-{price}".encode()).hexdigest(),1,scope_sha256=scoped)
    request=MenuMuseRequest(identity,PROVIDER,target,flow.CONTRACT,(asset,))
    ref=[{"asset_id":"source","page":1}]
    row={"name_original":WORDS["name"][source],"description_original":WORDS[description][source],
         "category_original":WORDS[section][source],"variant_original":WORDS["variant"][source],
         "notes_original":[WORDS["note"][source]],"source_locale":source,"sources":ref,"meal":daypart,
         "price_display":price,"options":[{"name":WORDS["option"][source],"group":WORDS[option_group][source],"price_text":"20"}]}
    # Exercise the same native normalization step as selected provider data,
    # using an explicitly attested synthetic original/target label pair.
    official=flow._native_item({"name_original":WORDS["official"][source],"name":WORDS["official"][target],
                                "name_translation":WORDS["official"][target],"source_locale":source,
                                "translation_locale":target,"translation_fields":["name_translation"],
                                "sources":ref,"price_display":"45"},target)
    if official["name_translation"]!=WORDS["official"][target]:raise AssertionError("native typed translation lost")
    if ambiguous_food and (source!="en" or target=="en"):
        raise ValueError("ambiguous-name control requires cross-language English source")
    items=[row,{**deepcopy(row),"price_display":"150"},
           {"name_original":AMBIGUOUS_FOOD_LABEL if ambiguous_food else FOOD_LABELS[source],
            "source_locale":source,"sources":ref,"price_display":"30"},official]
    if special:
        for text in sorted(EXCLUDED):
            items.append({"name_original":text,"source_locale":source,"sources":ref,"price_display":"11"})
        items.append({"name_original":"Fixture unknown language","source_locale":"und","sources":ref,"price_display":"12"})
    if many:
        for index in range(many):
            items.append({"name_original":f"{WORDS['name'][source]} {index:03d}","source_locale":source,"sources":ref,"price_display":str(index)})
    grant=Grant(f"fixture:{identity}:{scoped}",identity,PROVIDER,scoped,frozenset(LOCALES),frozenset(LOCALES),
                frozenset(TRANSLATABLE_FIELDS),10_000)
    if grant_mode=="none":grant=None
    elif grant_mode=="revoked":grant=replace(grant,revoked=True)
    elif grant_mode=="expired":grant=replace(grant,expires=0)
    elif grant_mode=="other":grant=replace(grant,identifier=grant.identifier+":separate-review")
    elif grant_mode=="wrong_scope":grant=replace(grant,scope="0"*64)
    elif grant_mode=="wrong_branch":grant=replace(grant,branch="unrelated-fixture")
    elif grant_mode=="wrong_provider":grant=replace(grant,provider="other-fictional-provider")
    elif grant_mode=="not_started":grant=replace(grant,starts=9_000)
    elif grant_mode=="no_shared_use":grant=replace(grant,sharing_approved=False)
    elif grant_mode=="wrong_locale":grant=replace(grant,target_locales=frozenset({"en"}) if target!="en" else frozenset({"ja"}))
    elif grant_mode=="limited":grant=replace(grant,fields=frozenset({"name_original"}))
    return Case(profile,market,target,source,request,{asset_url:attrs},items,grant,channel,3,alternate_oracle)


def model_answer(case,entry):
    """Independent authored oracle. No learned/model answer is used as ground truth."""
    text,source,target=entry["text"],entry["source_locale"],case.target
    if locale_matches(source,target):return text
    if source=="und" or text=="Fixture unresolved text":return None
    if text=="Fixture bare echo":return text  # actual answer validation rejects the echo
    if text=="Fixture explicitly preserved":return {"status":"preserved","text":text}
    if source=="en" and text==AMBIGUOUS_FOOD_LABEL and entry["field"]=="name_original":return None
    if text==FOOD_LABELS.get(source) and entry["field"]=="name_original":return FOOD_LABELS[target]
    for kind,labels in WORDS.items():
        if text==labels.get(source):
            if kind=="name":
                rendering="alternate" if case.alternate_oracle else "pickup_name" if case.channel=="pickup" else "name"
                return WORDS[rendering][target]
            return labels[target]
    prefix=WORDS["name"].get(source,"")+" "
    if prefix.strip() and text.startswith(prefix) and text[len(prefix):].isdigit():
        return WORDS["name"][target]+" "+text[len(prefix):]
    raise AssertionError("unregistered synthetic oracle text")


def expected(case,entry):
    answer=model_answer(case,entry)
    if isinstance(answer,dict):return answer["text"]
    if entry["text"]=="Fixture bare echo" and not locale_matches(entry["source_locale"],case.target):return None
    return answer


class ProbeCache(MenuMuseCache):
    def __init__(self,path,clock):
        super().__init__(path,clock=clock,ttl_seconds=LOCAL_TTL,enabled=True)
        self.reads=0
        self.hits=0

    def get_translation(self,*args,**kwargs):
        self.reads+=1
        found=super().get_translation(*args,**kwargs)
        self.hits+=int(found is not None)
        return found


def slots(case,items):
    return list(flow._translation_slots(items,case.request,case.source,case.attribution))


def residual_key(case,entry):
    return flow._text_id(entry,case.target)


def check_result(case,items):
    for owner,field,index,entry in slots(case,items):
        if flow._slot_value(owner,field,index)!=expected(case,entry):
            raise AssertionError("translated fixture differs from authored oracle")
    for original,localized in zip(case.items,items,strict=True):
        for key,value in original.items():
            if key.endswith("_translation"):continue
            if localized[key]!=value:raise AssertionError("source fixture field changed")


def run_translation(case,cache,*,projected=None):
    """Run the current batching/slot logic; defer only persistent L1 writes."""
    items=deepcopy(case.items)
    presented=slots(case,items)
    unique={residual_key(case,e):e for _,_,_,e in presented}
    trusted={id(items[case.official_index])} if case.official_index is not None else set()
    pending=flow._translate_items(items,case.request,case.source,cache,attribution=case.attribution,
                                  accept_prefilled=False,native_ids=trusted)
    if projected:
        # Only residual None slots may be filled; never override an exact
        # Food, locale, official or L1 value even if another slot matches.
        filled=set()
        for owner,field,index,entry in slots(case,items):
            key=residual_key(case,entry)
            if key in projected and flow._slot_value(owner,field,index) is None:
                flow._set_slot(owner,field,index,projected[key]);filled.add(key)
        if filled!=set(projected):raise AssertionError("shadow projected a nonresidual key")
        pending=flow._translate_items(items,case.request,case.source,cache,attribution=case.attribution,typed_source=True)
    unresolved=set()
    answered={}
    batches=[]
    while pending:
        if set(answered)&set(pending):raise AssertionError("repeated fixture pending identity")
        if (len(pending)>flow.MAX_TRANSLATION_FIELDS or sum(len(e["text"]) for e in pending.values())>flow.MAX_TRANSLATION_CHARS
                or len(compact(pending).encode())>flow.MAX_TRANSLATION_BYTES):
            raise AssertionError("fixture actual translation batch exceeds production bounds")
        validated=flow._translation_answers({key:model_answer(case,e) for key,e in pending.items()},pending)
        batches.append(dict(pending))
        for key,entry in pending.items():
            answer=validated[key]
            if answer!=expected(case,entry):raise AssertionError("answer validation differs from authored oracle")
            answered[key]=(entry,answer)
            if answer is None:unresolved.add(key)
        for owner,field,index,entry in slots(case,items):
            key=residual_key(case,entry)
            if key in validated and flow._slot_value(owner,field,index) is None:
                flow._set_slot(owner,field,index,validated[key])
        pending=flow._translate_items(items,case.request,case.source,cache,attribution=case.attribution,
                                        typed_source=True,unresolved=unresolved)
    check_result(case,items)
    return items,answered,batches,unresolved,len(presented),unique


def eligibility(case,entry,now):
    """Synthetic grant check is deliberately before any shadow key or read."""
    grant=case.grant
    if grant is None:return "no_grant"
    if grant.revoked:return "revoked"
    if now<grant.starts:return "grant_not_started"
    if now>=grant.expires:return "grant_expired"
    if not grant.sharing_approved:return "no_shared_use"
    if grant.branch!=case.request.restaurant_id or grant.provider!=case.request.source_provider:
        return "branch_or_provider"
    if entry["context"].get("source_scope")!=grant.scope:return "source_scope"
    if entry["source_locale"] not in grant.source_locales or case.target not in grant.target_locales:return "locale"
    if entry["field"] not in grant.fields:return "field"
    if entry["text"] in EXCLUDED or expected(case,entry) is None:return "unreviewed_or_unresolved"
    return None


@dataclass(frozen=True)
class Candidate:
    grant: str
    identity: dict
    answer: str
    expires: int


class Shadow:
    """A synthetic in-memory oracle store, not a service or actual L2 cache."""
    def __init__(self):
        self.entries={}
        self.conflicts=set()
        self.denied_grants={}

    def observe_grant(self,grant,now):
        # Revocation/expiry applies even if local L1 leaves no residual work.
        # A denied grant identity is never revived by later fixture replay.
        if grant is not None and (grant.revoked or now>=grant.expires):
            self.denied_grants[grant.identifier]="revoked" if grant.revoked else "grant_expired"
            for key in list(self.entries):
                if key[0]==grant.identifier:self.entries.pop(key)

    def probe(self,case,entry,answer,cache,now,stats):
        denied=eligibility(case,entry,now)
        if case.grant and case.grant.identifier in self.denied_grants:
            denied=self.denied_grants[case.grant.identifier]
        if denied is None and (not isinstance(answer,str) or answer!=expected(case,entry) or answer==entry["text"]):
            denied="unreviewed_or_unresolved"
        if denied is not None:
            stats["denied_"+denied]+=1
            return None,None
        stats["eligible_residual"]+=1
        # Use the production local identity, not the run-local response ID.
        field=entry["field"]
        original={field:[entry["text"]] if field=="notes_original" else entry["text"]}
        path,identity=cache._translation_path(case.request,original,entry["source_locale"],case.target,
                                                flow.TRANSLATION_POLICY,context=entry["context"])
        stats["shadow_key_builds"]+=1
        key=(case.grant.identifier,path.stem)
        prior=self.entries.get(key)
        if key in self.conflicts:
            stats["oracle_conflicts"]+=1
            return None,None
        if prior and prior.expires>now:
            if prior.identity!=identity or prior.answer!=answer:
                # A same-key conflict is not a hit. The reviewed synthetic
                # oracle detects it; an actual shared service would need an
                # independent review/fresh context, not blindly reuse it.
                self.conflicts.add(key);self.entries.pop(key,None)
                stats["oracle_conflicts"]+=1
                return None,None
            stats["shadow_hits"]+=1
            return prior.answer,None
        if prior:stats["shadow_expired"]+=1
        stats["eligible_misses"]+=1
        return None,(key,Candidate(case.grant.identifier,identity,answer,min(now+SHADOW_TTL,case.grant.expires)))


class Replay:
    def __init__(self,root):
        self.root=root
        self.caches={}
        self.now=1
        self.shadow=Shadow()

    def cache(self,profile):
        if profile not in self.caches:self.caches[profile]=ProbeCache(self.root/profile,lambda:self.now)
        return self.caches[profile]

    def play(self,case,*,now=None):
        if now is not None:self.now=now
        self.shadow.observe_grant(case.grant,self.now)
        cache=self.cache(case.profile)
        before_reads,before_hits=cache.reads,cache.hits
        result,answered,batches,unresolved,occurrences,unique=run_translation(case,cache)
        official_keys={key for key,entry in unique.items() if entry["field"]=="name_original" and entry["text"]==WORDS["official"][case.source]}
        same_locale_keys={key for key,entry in unique.items() if locale_matches(entry["source_locale"],case.target)}-official_keys
        food_keys={key for key,entry in unique.items() if entry["field"]=="name_original" and entry["text"]==FOOD_LABELS.get(entry["source_locale"])}-official_keys-same_locale_keys
        if set(answered)&(official_keys|same_locale_keys|food_keys):
            raise AssertionError("expected deterministic label unexpectedly became residual")
        stats=Counter(requests=1,field_occurrences=occurrences,unique_request_fields=len(unique),
                      duplicate_occurrences=occurrences-len(unique),local_cache_reads=cache.reads-before_reads,
                      local_cache_hits=cache.hits-before_hits,residual=len(answered),unresolved=len(unresolved),
                      baseline_batches=len(batches),baseline_prompt_bytes=sum(len(compact(x).encode()) for x in batches),
                      baseline_text_chars=sum(len(e["text"]) for e,_ in answered.values()),
                      food_known_fields=len(food_keys),same_locale_fields=len(same_locale_keys),
                      official_prefilled_fields=len(official_keys))
        hits={};writes=[]
        for key,(entry,answer) in answered.items():
            found,write=self.shadow.probe(case,entry,answer,cache,self.now,stats)
            if found is not None:hits[key]=found
            if write is not None:writes.append(write)
        projected,remaining,projected_batches,projected_unresolved,*_=run_translation(case,cache,projected=hits)
        if projected!=result or projected_unresolved!=unresolved or set(remaining)!=set(answered)-set(hits):
            raise AssertionError("shadow projection changed synthetic result or request identity")
        stats.update(projected_residual=len(remaining),projected_batches=len(projected_batches),
                     projected_prompt_bytes=sum(len(compact(x).encode()) for x in projected_batches),
                     projected_text_chars=sum(len(e["text"]) for e,_ in remaining.values()),
                     requests_with_batch_saved=int(len(projected_batches)<len(batches)))
        stats["saved_batches"]=stats["baseline_batches"]-stats["projected_batches"]
        stats["saved_prompt_bytes"]=stats["baseline_prompt_bytes"]-stats["projected_prompt_bytes"]
        stats["saved_text_chars"]=stats["baseline_text_chars"]-stats["projected_text_chars"]
        if (stats["eligible_residual"]!=stats["shadow_hits"]+stats["eligible_misses"]+stats["oracle_conflicts"]
                or stats["residual"]!=stats["eligible_residual"]+sum(n for key,n in stats.items() if key.startswith("denied_"))
                or stats["shadow_hits"]!=stats["residual"]-stats["projected_residual"]
                or stats["shadow_key_builds"]!=stats["eligible_residual"]):
            raise AssertionError("inconsistent synthetic replay counters")
        # Baseline—not shared copies—fills each profile's own cache. This
        # holds future L1 history constant across the paired replay.
        for entry,answer in answered.values():
            if answer is not None:flow._cache_text(cache,case.request,entry,answer)
        for key,candidate in writes:
            if candidate.answer is None:raise AssertionError("unresolved entry eligible for shadow write")
            self.shadow.entries[key]=candidate
            stats["shadow_writes"]+=1
        return stats,{entry["field"] for key,(entry,_) in answered.items() if key in hits}


_REPORT_COUNTS=("requests","field_occurrences","unique_request_fields","duplicate_occurrences","local_cache_reads","local_cache_hits",
                "same_locale_fields","food_known_fields","official_prefilled_fields","residual","eligible_residual","eligible_misses",
                "shadow_hits","shadow_key_builds","shadow_writes","shadow_expired","oracle_conflicts","unresolved","baseline_batches",
                "projected_residual","projected_batches","requests_with_batch_saved","saved_batches","baseline_prompt_bytes","projected_prompt_bytes",
                "saved_prompt_bytes","baseline_text_chars","projected_text_chars","saved_text_chars")


def ratios(stats):
    result={key:stats[key] for key in _REPORT_COUNTS}
    result.update({key:value for key,value in stats.items() if key.startswith("denied_")})
    result["all_residual_hit_pct"]=round(100*stats["shadow_hits"]/stats["residual"],2) if stats["residual"] else None
    result["eligible_residual_hit_pct"]=round(100*stats["shadow_hits"]/stats["eligible_residual"],2) if stats["eligible_residual"] else None
    result["requests_with_batch_saved_pct"]=round(100*stats["requests_with_batch_saved"]/stats["requests"],2) if stats["requests"] else None
    return result


def scenario(root,overlap):
    replay=Replay(root)
    pairs=list((market,target) for market in MARKETS for target in LOCALES)
    # The overlap is a fixture design parameter, not an inferred rate.
    overlap_order=[(market,target) for target in LOCALES for market in MARKETS]
    selected=set(overlap_order[:len(pairs)*overlap//100])
    # Four predetermined cross-language contexts have no synthetic sharing
    # grant. They still exercise normal local translation and appear in the
    # all-residual denominator, but never reach the shadow key builder.
    denied_indices={2,8,13,19}
    total=Counter();groups={k:Counter() for k in LOCALES};markets={m:Counter() for m in MARKETS}
    phases={"seed":Counter(),"warm":Counter(),"independent":Counter()}
    for phase,profiles in (("seed",("a",)),("warm",("a",)),("independent",("b","c"))):
        for profile in profiles:
            for number,(market,target) in enumerate(pairs):
                branch=f"branch-{number}" if profile=="a" or (market,target) in selected else f"{profile}-branch-{number}"
                case=case_for(profile,market,target,branch,price="110" if phase=="warm" else "100",
                              grant_mode="none" if number in denied_indices else "active")
                stats,_=replay.play(case)
                if stats["oracle_conflicts"]:raise AssertionError("unexpected synthetic assumption conflict")
                total.update(stats);phases[phase].update(stats);groups[target].update(stats);markets[market].update(stats)
    if phases["warm"]["residual"] or phases["warm"]["shadow_hits"] or (overlap==0 and total["shadow_hits"]):
        raise AssertionError("same-user warm or zero-overlap projection changed")
    return {"fixture_overlap_pct":overlap,"synthetic_shared_grant_context_count":len(pairs)-len(denied_indices),"totals":ratios(total),"phases":{k:ratios(v) for k,v in phases.items()},
            "by_target":{k:ratios(v) for k,v in groups.items()},"by_market":{k:ratios(v) for k,v in markets.items()}}


def controls(root):
    replay=Replay(root)
    outcomes={}
    def play(label,profile,**kwargs):
        now=kwargs.pop("now",None)
        case=case_for(profile,kwargs.pop("market","TW"),kwargs.pop("target","en"),kwargs.pop("branch","control"),**kwargs)
        stats,fields=replay.play(case,now=now)
        outcomes[label]=ratios(stats)
        return stats,fields
    seed,_=play("seed","seed")
    assert seed["residual"]>0 and seed["shadow_hits"]==0
    warm,_=play("same_profile_price_only","seed",price="110")
    assert warm["residual"]==warm["shadow_hits"]==0
    fresh,_=play("independent_profile_price_only","fresh",price="120")
    assert fresh["shadow_hits"]==fresh["residual"]>0
    for label,kwargs in (("different_branch",{"branch":"other-control"}), ("different_market",{"market":"JP","source":"zh-TW"}),
                        ("different_channel",{"channel":"pickup"}), ("different_service_schedule",{"daypart":"dinner"}),
                        ("different_source_scope",{"scope":"menu-b"}), ("different_grant_partition",{"grant_mode":"other"}),
                        ("different_target_locale",{"target":"zh-CN"}), ("different_source_locale",{"source":"zh-CN"})):
        stats,_=play(label,label,**kwargs)
        assert stats["shadow_hits"]==0,label
    # Target-locale pair isolation, specifically the two Chinese variants.
    play("traditional_target_seed","trad",market="JP",target="zh-TW",branch="script-control")
    stats,_=play("simplified_target_new_profile","simp",market="JP",target="zh-CN",branch="script-control")
    assert stats["shadow_hits"]==0
    changed,fields=play("changed_description","desc",description="changed_description")
    assert changed["shadow_hits"]>0 and "name_original" not in fields and "description_original" not in fields
    changed,fields=play("changed_section","section",section="other_section")
    assert "name_original" not in fields and "category_original" not in fields
    play("changed_option_group","option",option_group="changed_group")
    for mode in ("none","wrong_scope","wrong_branch","wrong_provider","wrong_locale","not_started","no_shared_use"):
        stats,_=play("grant_"+mode,"grant-"+mode,grant_mode=mode)
        assert stats["residual"]>0 and stats["shadow_hits"]==stats["shadow_key_builds"]==stats["shadow_writes"]==0,mode
    for mode in ("revoked","expired"):
        branch="grant-control-"+mode
        play("grant_seed_"+mode,"grant-seed-"+mode,branch=branch)
        stats,_=play("grant_"+mode,"grant-"+mode,branch=branch,grant_mode=mode)
        assert stats["residual"]>0 and stats["shadow_hits"]==stats["shadow_key_builds"]==stats["shadow_writes"]==0,mode
        repeated,_=play("grant_reactivation_blocked_"+mode,"grant-repeated-"+mode,branch=branch)
        assert repeated["residual"]>0 and repeated["shadow_key_builds"]==0,mode
    stats,_=play("grant_field_limited","limited",grant_mode="limited")
    assert stats["denied_field"]>0 and stats["shadow_hits"]<stats["residual"]
    stats,_=play("semantic_same_key_conflict","conflict",alternate_oracle=True)
    assert stats["oracle_conflicts"]>0 and stats["shadow_hits"]<stats["eligible_residual"]
    play("expiry_seed","expiry-a",branch="expiry-control")
    stats,_=play("shadow_expiry","expiry-b",branch="expiry-control",now=1+SHADOW_TTL)
    assert stats["shadow_hits"]==0 and stats["shadow_expired"]==stats["eligible_residual"] and stats["oracle_conflicts"]==0
    play("local_expiry_seed","local-expiry",branch="local-expiry-control",grant_mode="none")
    stats,_=play("local_before_expiry","local-expiry",branch="local-expiry-control",grant_mode="none",now=SHADOW_TTL+LOCAL_TTL)
    assert stats["residual"]==0
    stats,_=play("local_expiry","local-expiry",branch="local-expiry-control",grant_mode="none",now=1+SHADOW_TTL+LOCAL_TTL)
    assert stats["residual"]>0 and stats["shadow_key_builds"]==0
    stats,_=play("special_unresolved_seed","special-a",branch="special",special=True)
    assert stats["unresolved"]==3 and stats["denied_unreviewed_or_unresolved"]>0 and stats["denied_locale"]>0
    stats,_=play("special_unresolved_replay","special-b",branch="special",special=True)
    assert stats["unresolved"]==3 and stats["shadow_hits"]<stats["residual"]
    # A broad label with more than one identity must reach unresolved
    # translation rather than be silently promoted to a known exact label.
    # No synthetic sharing grant is assigned to this negative control.
    stats,_=play("ambiguous_food_label","ambiguous",market="US",target="ja",branch="ambiguous",
                 grant_mode="none",ambiguous_food=True)
    assert stats["food_known_fields"]==0 and stats["unresolved"]==1 and stats["residual"]==8
    assert stats["shadow_key_builds"]==stats["shadow_hits"]==stats["shadow_writes"]==0
    stats,_=play("multi_batch_seed","many-a",branch="many",many=105)
    assert stats["baseline_batches"]>1
    stats,_=play("multi_batch_independent","many-b",branch="many",many=105)
    assert stats["saved_batches"]>1 and stats["projected_batches"]==0
    return outcomes


def benchmark():
    def no_network(*args,**kwargs):raise AssertionError("offline replay attempted network")
    with TemporaryDirectory(prefix="tabetai-shared-eligibility-") as folder, \
            patch("socket.socket",side_effect=no_network),patch("socket.create_connection",side_effect=no_network), \
            patch("socket.getaddrinfo",side_effect=no_network),patch("urllib.request.urlopen",side_effect=no_network):
        root=Path(folder)
        return {"kind":"synthetic_offline_shadow_ceiling","rights_evidence":"no_demonstrated_real_menu_translation_grants",
                "shared_service":"not_implemented","actual_network_requests":0,"actual_model_calls":0,
                "locales":list(LOCALES),"markets":list(MARKETS),"scenarios":[scenario(root/f"scenario-{n}",n) for n in (0,25,60)],
                "controls":controls(root/"controls")}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    print(json.dumps(benchmark(),ensure_ascii=False,sort_keys=True,indent=2))


if __name__=="__main__":main()
