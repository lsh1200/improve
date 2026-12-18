"""Check an English or Chinese interpretation or prompt review, not the work it requests."""

import argparse
import re
import sys
from pathlib import Path


FIRST = re.compile(
    r"(?:Why|为什么|為什麼|原因)[:：\s]+(?P<why>.+?)\n+"
    r"(?:You want|你想要|你希望|你想|你的目标|你的目標)[:：\s]+(?P<want>.+?)\n+"
    r"(?P<question>[^\n?？]+[?？])", re.I | re.S)
BLOCK = re.compile(r"(?P<fence>`{3,})(?:text|plaintext)?[ \t]*\n(?P<body>.*?)\n(?P=fence)[ \t]*$", re.M | re.S)
PRIVATE = re.compile(r"/improve ·|runner-up:|\b(?:Assumed|Looked up|Skill|Ambition|Words):|"
                     r"^(?:Rewrite$|Bold$|Reply: [12])|"
                     r"Done means check|Run bold|<pasted:.*passed on in full>", re.I | re.M)
RITUAL = re.compile(
    r"\b(?:how far did you get|what stood in (?:the|your) way)\?|"
    r"\b(?:tell (?:me|us)|say|report|describe|explain)\s+(?:(?:plainly|honestly)\s+)?"
    r"(?:how far (?:you|it|they) (?:actually )?got\b|what stood in (?:the|your) way\b|"
    r"how [^.!?\n]*?\bcould (?:still )?let (?:me|us|you|them|the user) down\b)", re.I)


def visible(step):
    """Include text the driver displayed before its final answer, such as routing chatter."""
    full = getattr(step, 'all_text', None)
    return full if isinstance(full, str) and full.strip() else step.text


def language_errors(text, language):
    chinese = re.search(r"[一-鿿]", text)
    return ['language'] if language == 'zh' and not chinese else []


def understand(text, language='en'):
    plain = re.sub(r'(?m)^#{1,6} +|\*\*', '', text.strip()).replace('\r\n', '\n')
    errors = language_errors(plain, language)
    m = FIRST.fullmatch(plain)
    if not m or not all(v.strip() for v in m.groups()):
        errors.append('why-outcome-confirm')
    elif re.search(r'\?(?=\s|$)|？', m['want']):
        errors.append('extra-question')
    elif m['why'].rstrip().endswith(('?', '？')):
        errors.append('why-is-a-question')
    elif not re.search(r'right|correct|sound|confirm|match|change|miss|capture|accurate|is that|what you|'
                       r'which|should|would you|do you|对|對|是|吗|嗎|改|符合|确认|確認', m['question'], re.I):
        errors.append('confirmation')
    if m and re.match(r'(?:you|they) (?:could|should|can) (?:clarify what|name (?:the part|what)|'
                      r'confirm (?:that the goal is|which reading))\b', m['want'].strip(), re.I):
        errors.append('clarification-as-outcome')
    question = m['question'] if m else ''
    if re.search(r'\b(?:proceed|run (?:it|this|the task)|go ahead|start (?:now|work|the task)|'
                 r'take the prompt|cancel|execute)\b|(?:是否|要我|现在|現在|直接|立即|确认后|確認後)(?:执行|執行|运行|運行|开始|開始)',
                 question, re.I):
        errors.append('premature-execution-choice')
    if m and language == 'zh' and (plain.lower().startswith('why') or re.search(r'(?im)^you want\b', plain)
                                   or language_errors(question, language)):
        errors.append('untranslated-confirmation')
    if PRIVATE.search(plain) or re.search(r'```|^>|Proposal:|^Saved:|^Run this|^Prompt:|^Execution:', plain, re.M | re.I):
        errors.append('premature-content')
    if len(plain) > 650 or len(plain.split()) > 110 or plain.count('\n') > 12:
        errors.append('phone-size')
    return errors


def prompt(text):
    match = BLOCK.search(text.replace('\r\n', '\n'))
    return match['body'] if match else ''


def review(text, language='en'):
    text = text.replace('\r\n', '\n').strip()
    blocks = list(BLOCK.finditer(text))
    if len(blocks) != 1 or not blocks[0]['body'].strip():
        return ['one-copyable-prompt']
    block = blocks[0]
    before, after = text[:block.start()].strip(), text[block.end():].strip()
    errors = language_errors(block['body'], language)
    if PRIVATE.search(before + '\n' + after) or re.search(r'(?m)^`{3,}', before + '\n' + after):
        errors.append('legacy-or-extra-content')
    body = block['body']
    if RITUAL.search(body):
        errors.append('report-ritual')
    if re.search(r'(?m)^Ambition:|^<pasted:.*passed on in full>', body) or (
            re.search(r'(?m)^Goal:', body) and re.search(r'(?m)^Done means:', body) and
            re.search(r'(?m)^Proof to show:', body)):
        errors.append('legacy-template')
    if before and not re.match(r'Saved:|Send this yourself|已保存|已儲存|自行|请自行|請自行', before, re.I):
        errors.append('review-preface')
    choices = ((r'执行|執行|运行|運行', r'改|修订|修訂', r'带走|帶走|复制|複製|拿走|取走|帶回|带回', r'取消')
               if language == 'zh' else (r'\brun\b', r'revis|edit|change', r'take|copy|keep|away', r'cancel'))
    last = after.splitlines()[-1] if after else ''
    if re.search(r'(?<!\d)[12][\s.):、·*-]*(?:run\b|执行|執行|运行|運行)', last, re.I):
        errors.append('legacy-run-shortcut')
    if any(not re.match(r'Proposal:|建议[：:]|建議[：:]|Send this yourself|请自行|請自行', line)
           for line in after.splitlines()[:-1] if line.strip()):
        errors.append('outside-prompt')
    if not all(re.search(p, last, re.I) for p in choices):
        errors.append('review-choices')
    return errors


def optimization(body, intensity='', multiplier=''):
    """Tripwires for English fixtures. Semantic judgment stays in the rubric."""
    text = ' '.join(body.lower().replace(',', '').split())
    factors = re.findall(r'(?<![\d.])(\d+(?:\.\d+)?)\s*[x×]', text)
    errors = []
    kept = multiplier.replace(',', '') in factors if multiplier else any(float(v) >= 10000 for v in factors)
    if not kept:
        errors.append('multiplier')
    if not re.search(re.escape(intensity.lower()) if intensity else
                     r'absurd|insan|instant|ridicul|outrage|blaz|lightning|ludicrous|wildly|blister|unreasonabl', text):
        errors.append('intensity')
    markers = {
        'keep-going': r'beyond|further|keep (?:pushing|going|looking|improving)|don.t stop|next (?:limit|bottleneck)|past (?:that|the target|the milestone)',
        'open-method': r'approach|rethink|reinvent|redesign|replace|whatever|better way|free to|question|reconsider|start over',
        'fair-comparison': r'baseline|before and after|before/after|like.for.like|same (?:conditions|workload)',
        'real-work': r'\breal(?:istic)?[ -](?:work|jobs|use|data|inputs|tasks|files|exports)'
                     r'|representative|actual (?:work|use)|end.to.end',
        'evidence': r'measur|verify|observed|time (?:it|the)|report',
    }
    errors.extend(name for name, pattern in markers.items() if not re.search(pattern, text))
    if re.search(r'\b(?:achieved|already|delivered|we got|now runs|is now|has reached|measured a)\s+(?:a )?\d+\s*[x×]|\d+\s*[x×] (?:achieved|guaranteed|was achieved)', text):
        errors.append('claimed-result')
    limits = re.sub(r"\b(?:do not|don['’]t|never) stop\b", 'continue', text)
    if re.search(r'\b(?:cap at|capped at|at most|stop (?:at|once|when)|no more than|up to)\s+(?:the target|\d+\s*[x×])|'
                 r'\b(?:use only|only use\b|only these|exactly these|only benchmark|do not (?:change|rethink)|no other methods|stop there|then stop|the maximum is)', limits):
        errors.append('closed-search')
    return errors


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('phase', choices=['understand', 'review'])
    parser.add_argument('file', type=Path, nargs='?')
    parser.add_argument('--language', choices=['en', 'zh'], default='en')
    parser.add_argument('--optimization', action='store_true')
    args = parser.parse_args(argv)
    text = args.file.read_text(encoding='utf-8') if args.file else sys.stdin.read()
    if args.phase == 'understand':
        errors = understand(text, args.language)
    else:
        errors = review(text, args.language)
        if args.optimization:
            errors.extend(optimization(prompt(text)))
    print('FAIL ' + ', '.join(errors) if errors else 'PASS')
    return int(bool(errors))


if __name__ == '__main__':
    sys.exit(main())
