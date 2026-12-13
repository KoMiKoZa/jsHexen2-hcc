
//**************************************************************************
//**
//** stmt.c
//**
//** $Header: /H2 Mission Pack/Tools/source5.0/hcc/stmt.c 1     1/26/98 12:25p Jmonroe $
//**
//**************************************************************************

// HEADER FILES ------------------------------------------------------------

#include "hcc.h"

// MACROS ------------------------------------------------------------------

#define MAX_STATEMENT_DEPTH 64
#define MAX_CASE 256
#define MAX_BREAK 256
#define MAX_CONTINUE 128

// TYPES -------------------------------------------------------------------

typedef enum
{
	SCONTEXT_FUNCTION,
	SCONTEXT_IF,
	SCONTEXT_ELSE,
	SCONTEXT_SWITCH,
	SCONTEXT_LOOP
} scontext_t;

typedef struct
{
	int level;
	dstatement_t *patch;
} patchInfo_t;

typedef struct
{
	int level;
	int line;
	def_t *value1;
	def_t *value2;
	qboolean isDefault;
	int statement;
	etype_t type;
} caseInfo_t;

// EXTERNAL FUNCTION PROTOTYPES --------------------------------------------

// PUBLIC FUNCTION PROTOTYPES ----------------------------------------------

// PRIVATE FUNCTION PROTOTYPES ---------------------------------------------

static qboolean ParseStatement(scontext_t owner);
static void ParseReturn(void);
static void ParseLoop(void);
static void ParseWhile(void);
static void ParseUntil(void);
static void ParseDo(void);
static void ParseIf(void);
static void ParseFor(void);
static void ParseLocalDefs(void);
static void ParseSwitch(void);
static void ParseCase(void);
static void ParseBreak(void);
static void ParseContinue(void);
static void ParseDefault(void);
static void ParseThinktime(void);
static def_t *Condition(def_t *e, int *ifOpcode);
static void AddCase(etype_t type, def_t *value1, def_t *value2,
	qboolean isDefault, int line);
static int GetCaseInfo(caseInfo_t **info);
static void AddBreak(void);
static void FixBreaks(void);
static void AddContinue(void);
static void FixContinues(int statement);

// EXTERNAL DATA DECLARATIONS ----------------------------------------------

// PUBLIC DATA DEFINITIONS -------------------------------------------------

type_t *st_ReturnType;
qboolean st_ReturnParsed;
int hcc_KeepIfVectorBug;

// PRIVATE DATA DEFINITIONS ------------------------------------------------

static int CaseIndex;
static int BreakIndex;
static int ContinueIndex;
static int StatementIndex;
static int ContextLevel;
static int LoopLevel;
static caseInfo_t CaseInfo[MAX_CASE];
static patchInfo_t BreakInfo[MAX_BREAK];
static patchInfo_t ContinueInfo[MAX_CONTINUE];

// CODE --------------------------------------------------------------------

//==========================================================================
//
// ST_ParseStatement
//
//==========================================================================

void ST_ParseStatement(void)
{
	CaseIndex = 0;
	BreakIndex = 0;
	ContinueIndex = 0;
	StatementIndex = 0;
	ContextLevel = 0;
	LoopLevel = 0;
	ParseStatement(SCONTEXT_FUNCTION);
}

//==========================================================================
//
// ParseStatement
//
//==========================================================================

// [2026-12-13] Komi - Only a direct break or continue at the end of a block guarantees a jump past the switch table.
static qboolean ParseStatement(scontext_t owner)
{
	qboolean endsWithJump = false;

	if(StatementIndex == MAX_STATEMENT_DEPTH)
	{
		MS_ParseError("statement overflow");
	}
	StatementIndex++;
	CO_ClearReturns();

	if(TK_CHECK(TK_LBRACE))
	{
		// [2026-11-14] Komi - -fte: an empty block "{ }"
		if(!(hcc_Fte && TK_CHECK(TK_RBRACE)))
		do
		{
			endsWithJump = ParseStatement(owner);
		} while(!TK_CHECK(TK_RBRACE));
		StatementIndex--;
		return endsWithJump;
	}

	if(TK_CHECK(TK_SEMICOLON))
	{
		StatementIndex--;
		return false;
	}
	if(LX_CheckFetch("return"))
	{
		ParseReturn();
		StatementIndex--;
		return false;
	}
	if(LX_CheckFetch("loop"))
	{
		ParseLoop();
		StatementIndex--;
		return false;
	}
	if(LX_CheckFetch("while"))
	{
		ParseWhile();
		StatementIndex--;
		return false;
	}
	if(LX_CheckFetch("until"))
	{
		ParseUntil();
		StatementIndex--;
		return false;
	}
	if(LX_CheckFetch("do"))
	{
		ParseDo();
		StatementIndex--;
		return false;
	}
	if(LX_Check("switch"))
	{
		ParseSwitch();
		StatementIndex--;
		return false;
	}
	if(LX_CheckFetch("case"))
	{
		if(owner != SCONTEXT_SWITCH)
		{
			MS_ParseError("misplaced case");
		}
		ParseCase();
		StatementIndex--;
		return false;
	}
	if(LX_CheckFetch("break"))
	{
		if(ContextLevel == 0)
		{
			MS_ParseError("misplaced break");
		}
		ParseBreak();
		StatementIndex--;
		return true;
	}
	if(LX_CheckFetch("continue"))
	{
		if(LoopLevel == 0)
		{
			MS_ParseError("misplaced continue");
		}
		ParseContinue();
		StatementIndex--;
		return true;
	}
	if(LX_CheckFetch("default"))
	{
		if(owner != SCONTEXT_SWITCH)
		{
			MS_ParseError("misplaced default");
		}
		ParseDefault();
		StatementIndex--;
		return false;
	}
	if(LX_CheckFetch("thinktime"))
	{
		ParseThinktime();
		StatementIndex--;
		return false;
	}
	if(LX_CheckFetch("local"))
	{
		ParseLocalDefs();
		StatementIndex--;
		return false;
	}
	if(LX_Check("float") || LX_Check("vector")
		|| LX_Check("entity") || LX_Check("string")
		|| LX_Check("void")
		|| (hcc_Fte && (LX_Check("const") || LX_Check("nosave"))))
	{
		ParseLocalDefs();
		StatementIndex--;
		return false;
	}
	if(LX_CheckFetch("if"))
	{
		ParseIf();
		StatementIndex--;
		return false;
	}
	if(hcc_Fte && LX_CheckFetch("for"))
	{
		ParseFor();
		StatementIndex--;
		return false;
	}

	EX_Expression(TOP_PRIORITY);
	// [2026-11-14] Komi - -fte: "a = 1, b = 2;" runs both, as in FTEQCC
	while(hcc_Fte && TK_CHECK(TK_COMMA))
	{
		CO_ClearReturns();
		EX_Expression(TOP_PRIORITY);
	}
	LX_Require(";");
	CO_ClearReturns();
	StatementIndex--;
	return false;
}

//==========================================================================
//
// ParseReturn
//
//==========================================================================

static void ParseReturn(void)
{
	def_t *e;

	//if(TK_CHECK(TK_SEMICOLON))
	if(pr_tokenclass == TK_SEMICOLON)
	{
		if(st_ReturnType->type != ev_void)
		{
			MS_ParseError("missing return value");
		}
		CO_GenCode(&pr_opcodes[OP_RETURN], 0, 0);
		LX_Fetch();
		return;
	}
	e = EX_Expression(TOP_PRIORITY);
	if(e->type != st_ReturnType)
	{
		MS_ParseError("return type mismatch");
	}
	LX_Require(";");
	CO_GenCode(&pr_opcodes[OP_RETURN], e, 0);
	st_ReturnParsed = true;
}

//==========================================================================
//
// ParseLoop
//
//==========================================================================

// [2026-12-13] Komi - A loop owns even an unbraced body, and a switch inside it cannot take ownership of continue.
static void ParseLoopBody(void)
{
	ContextLevel++;
	LoopLevel++;
	ParseStatement(SCONTEXT_LOOP);
	LoopLevel--;
	ContextLevel--;
}

static void ParseLoop(void)
{
	dstatement_t *patch1;
	def_t tempDef;
	int contStatement;

	contStatement = numstatements;
	patch1 = &statements[numstatements];
	ParseLoopBody();
	tempDef.ofs = patch1 - &statements[numstatements];
	CO_GenCode(&pr_opcodes[OP_GOTO], &tempDef, 0);
	FixContinues(contStatement);
	FixBreaks();
}

//==========================================================================
//
// ParseWhile
//
//==========================================================================

static void ParseWhile(void)
{
	def_t *e;
	dstatement_t *patch1, *patch2;
	int ifOpcode;
	def_t tempDef;
	int contStatement;

	LX_Require("(");
	contStatement = numstatements;
	patch2 = &statements[numstatements];
	e = EX_Expression(TOP_PRIORITY);
	ifOpcode = OP_IFNOT;
	e = Condition(e, &ifOpcode);
	LX_Require(")");
	LX_CheckFetch("do");
	patch1 = &statements[numstatements];
	CO_GenCode(&pr_opcodes[ifOpcode], e, 0);
	ParseLoopBody();
	tempDef.ofs = patch2 - &statements[numstatements];
	CO_GenCode(&pr_opcodes[OP_GOTO], &tempDef, 0);
	patch1->b = &statements[numstatements] - patch1;
	FixContinues(contStatement);
	FixBreaks();
}

//==========================================================================
//
// ParseUntil
//
//==========================================================================

static void ParseUntil(void)
{
	def_t *e;
	dstatement_t *patch1, *patch2;
	int ifOpcode;
	def_t tempDef;
	int contStatement;

	LX_Require("(");
	contStatement = numstatements;
	patch2 = &statements[numstatements];
	e = EX_Expression(TOP_PRIORITY);
	ifOpcode = OP_IF;
	e = Condition(e, &ifOpcode);
	LX_Require(")");
	LX_CheckFetch("do");
	patch1 = &statements[numstatements];
	CO_GenCode(&pr_opcodes[ifOpcode], e, 0);
	ParseLoopBody();
	tempDef.ofs = patch2 - &statements[numstatements];
	CO_GenCode(&pr_opcodes[OP_GOTO], &tempDef, 0);
	patch1->b = &statements[numstatements] - patch1;
	FixContinues(contStatement);
	FixBreaks();
}

//==========================================================================
//
// ParseDo
//
//==========================================================================

static void ParseDo(void)
{
	def_t *e;
	dstatement_t *patch1;
	int ifOpcode;
	def_t tempDef;
	int contStatement;

	patch1 = &statements[numstatements];
	ParseLoopBody();
	if(LX_CheckFetch("until"))
	{
		ifOpcode = OP_IFNOT;
	}
	else
	{
		LX_Require("while");
		ifOpcode = OP_IF;
	}
	LX_Require("(");
	contStatement = numstatements;
	e = EX_Expression(TOP_PRIORITY);
	e = Condition(e, &ifOpcode);
	LX_Require(")");
	LX_Require(";");
	tempDef.ofs = patch1 - &statements[numstatements];
	CO_GenCode(&pr_opcodes[ifOpcode], e, &tempDef);
	FixContinues(contStatement);
	FixBreaks();
}

//==========================================================================
//
// ParseIf
//
//==========================================================================

static void ParseIf(void)
{
	def_t *e;
	dstatement_t *patch1, *patch2;
	int ifOpcode;
	qboolean negate;

	// [2026-11-14] Komi - -fte: FTEQCC reads "if !(x)" as "if (!(x))", with
	// the ! of x's type: for a string, NOT_S makes an empty string count as false
	negate = hcc_Fte && TK_CHECK(TK_NOT);
	if(!negate && LX_CheckFetch("not"))
	{
		ifOpcode = OP_IF;
	}
	else
	{
		ifOpcode = OP_IFNOT;
	}

	LX_Require("(");
	e = EX_Expression(TOP_PRIORITY);
	if(negate)
	{
		e = EX_Not(e);
	}
	e = Condition(e, &ifOpcode);
	LX_Require(")");

	patch1 = &statements[numstatements];
	CO_GenCode(&pr_opcodes[ifOpcode], e, 0);

	ParseStatement(SCONTEXT_IF);

	if(LX_CheckFetch("else"))
	{
		patch2 = &statements[numstatements];
		CO_GenCode(&pr_opcodes[OP_GOTO], 0, 0);
		patch1->b = &statements[numstatements] - patch1;
		ParseStatement(SCONTEXT_ELSE);
		patch2->a = &statements[numstatements] - patch2;
	}
	else
	{
		patch1->b = &statements[numstatements] - patch1;
	}
}

//==========================================================================
//
// ParseFor
//
// [2026-11-14] Komi - -fte: for (start; condition; step) statement.
// The step is parsed before the statement but runs after it, so it is placed
// between the test and the statement and jumped over on the way in:
//
//   start
//   test:  IFNOT condition, end
//          GOTO body
//   step:  step
//          GOTO test
//   body:  statement
//          GOTO step        (continue jumps to step, break to end)
//   end:
//
//==========================================================================

static void ParseFor(void)
{
	def_t *e;
	def_t tempDef;
	int ifOpcode;
	int test, exitJump, bodyJump, step;

	memset(&tempDef, 0, sizeof(tempDef));
	LX_Require("(");
	if(LX_CheckFetch("local") || LX_Check("float") || LX_Check("vector")
		|| LX_Check("entity") || LX_Check("string"))
	{ // A declaration, which reads its own ";"
		ParseLocalDefs();
	}
	else
	{
		if(!TK_TEST(TK_SEMICOLON))
		{
			do
			{
				EX_Expression(TOP_PRIORITY);
			} while(TK_CHECK(TK_COMMA));
		}
		LX_Require(";");
	}
	CO_ClearReturns();

	test = numstatements;
	exitJump = -1;
	if(!TK_TEST(TK_SEMICOLON))
	{
		e = EX_Expression(TOP_PRIORITY);
		ifOpcode = OP_IFNOT;
		e = Condition(e, &ifOpcode);
		exitJump = numstatements;
		CO_GenCode(&pr_opcodes[ifOpcode], e, 0);
	}
	LX_Require(";");
	CO_ClearReturns();

	bodyJump = numstatements;
	CO_GenCode(&pr_opcodes[OP_GOTO], 0, 0);
	step = numstatements;
	if(!TK_TEST(TK_RPAREN))
	{
		do
		{
			EX_Expression(TOP_PRIORITY);
		} while(TK_CHECK(TK_COMMA));
	}
	LX_Require(")");
	CO_ClearReturns();
	tempDef.ofs = test - numstatements;
	CO_GenCode(&pr_opcodes[OP_GOTO], &tempDef, 0);
	statements[bodyJump].a = numstatements - bodyJump;

	ParseLoopBody();
	tempDef.ofs = step - numstatements;
	CO_GenCode(&pr_opcodes[OP_GOTO], &tempDef, 0);
	if(exitJump >= 0)
	{
		statements[exitJump].b = numstatements - exitJump;
	}
	FixContinues(step);
	FixBreaks();
}

//==========================================================================
//
// Condition
//
// [2026-11-13] Komi - IF and IFNOT test a single float, so HCC's
// if (v), while (v) and the other vector conditions tested only v_x: a
// vector along y or z counted as zero. Now NOT_V tests all three, as !v
// always did, and the jump is reversed to match. -noifvecfix keeps HCC's
// original behavior.
//
//==========================================================================

static def_t *Condition(def_t *e, int *ifOpcode)
{
	if(e == NULL || e->type->type != ev_vector || hcc_KeepIfVectorBug)
	{
		return e;
	}
	// [2026-11-14] Komi - -fte: FTEQCC tests all three by default, so code
	// written for it means what it now gets
	if(!hcc_Fte)
	{
		MS_ParseWarning("this vector condition tests x, y and z: "
			"Raven's HCC tested only x");
	}
	*ifOpcode = *ifOpcode == OP_IF ? OP_IFNOT : OP_IF;
	return CO_GenCode(&pr_opcodes[OP_NOT_V], e, 0);
}

//==========================================================================
//
// ParseLocalDefs
//
//==========================================================================

static void ParseLocalDefs(void)
{
	// [2026-11-12] Komi - -ot: temps made so far get their registers
	// here, before these locals, so the ones that keep a register of their own
	// stay inside the saved locals range.
	CO_TempFlush();
	CO_ParseDefs();
	locals_end = numpr_globals;
}

//==========================================================================
//
// ParseSwitch
//
//==========================================================================

static void ParseSwitch(void)
{
	int i;
	def_t *e;
	int count;
	int opcode;
	def_t tempDef;
	caseInfo_t *cInfo;
	dstatement_t *dispatch, *exitJump = NULL;
	int defaultStatement;
	etype_t switchType;
	const char *unsupported = NULL;
	int line = lx_SourceLine;

	LX_Fetch();
	LX_Require("(");
	e = EX_Expression(TOP_PRIORITY);
	LX_Require(")");
	switchType = e->type->type;
	switch(switchType)
	{
	case ev_float:
		opcode = OP_SWITCH_F;
		break;
	case ev_string:
		opcode = OP_SWITCH_S;
		unsupported = "string";
		break;
	case ev_vector:
		opcode = OP_SWITCH_V;
		unsupported = "vector";
		break;
	case ev_entity:
		opcode = OP_SWITCH_E;
		unsupported = "entity";
		break;
	case ev_function:
		opcode = OP_SWITCH_FNC;
		unsupported = "function";
		break;
	default:
		MS_ParseError("bad type for switch");
		break;
	}
	// [2026-12-13] Komi - Other engines may support these opcodes, but jsHexen2 stops when it executes one.
	if(unsupported)
	{
		MS_ParseWarningAt(line, "jsHexen2 cannot run %s switches. Use a float switch or if statements",
			unsupported);
	}
	dispatch = &statements[numstatements];
	CO_GenCode(&pr_opcodes[opcode], e, NULL);
	ContextLevel++;
	if(!ParseStatement(SCONTEXT_SWITCH))
	{
		exitJump = &statements[numstatements];
		CO_GenCode(&pr_opcodes[OP_GOTO], NULL, NULL);
	}
	ContextLevel--;
	// [2026-12-13] Komi - Dispatch starts after the exit that keeps the last case from falling into the table.
	dispatch->b = &statements[numstatements]-dispatch;

	count = GetCaseInfo(&cInfo);
	if(count == 0)
	{
		MS_ParseError("switch has no case");
	}
	defaultStatement = -1;
	for(i = 0; i < count; i++, cInfo++)
	{
		if(cInfo->isDefault == true)
		{
			if(defaultStatement != -1)
			{
				MS_ParseError("duplicate default");
			}
			defaultStatement = cInfo->statement;
			continue;
		}
		if(cInfo->type != switchType)
		{
			MS_ParseError("type mismatch within switch");
		}
		tempDef.ofs = &statements[cInfo->statement]
			-&statements[numstatements];
		if(cInfo->value2 == NULL)
		{
			CO_GenCodeDirect(&pr_opcodes[OP_CASE],
				cInfo->value1, &tempDef, NULL);
		}
		else
		{
			CO_GenCodeDirect(&pr_opcodes[OP_CASERANGE],
				cInfo->value1, cInfo->value2, &tempDef);
		}
	}
	if(defaultStatement != -1)
	{
		tempDef.ofs = &statements[defaultStatement]
			-&statements[numstatements];
		CO_GenCode(&pr_opcodes[OP_GOTO], &tempDef, 0);
	}

	if(exitJump != NULL)
	{
		exitJump->a = &statements[numstatements]-exitJump;
	}

	FixBreaks();
}

//==========================================================================
//
// ParseCase
//
//==========================================================================

static def_t *ParseCaseValue(void)
{
	int start = numstatements;
	def_t *value = EX_Expression(TOP_PRIORITY);

	// [2026-12-13] Komi - Switch dispatch skips the body where instructions for a calculated label would run.
	if(numstatements != start || !value)
	{
		MS_ParseError("case value must be a literal or name");
	}
	return value;
}

static void ParseCase(void)
{
	def_t *e;
	def_t *e2;

	do
	{
		int line = lx_SourceLine;
		e = ParseCaseValue();
		if(TK_CHECK(TK_RANGE))
		{
			e2 = ParseCaseValue();
			if(e->type->type != ev_float || e2->type->type != ev_float)
			{
				MS_ParseError("type mismatch for case range");
			}
		}
		else
		{
			e2 = NULL;
		}
		AddCase(e->type->type, e, e2, false, line);
	} while(TK_CHECK(TK_COMMA));
	LX_Require(":");
}

//==========================================================================
//
// AddCase
//
//==========================================================================

// [2026-12-13] Komi - Named values can change before dispatch, so only compare literal endpoints.
static qboolean LiteralRange(const caseInfo_t *label, float *low, float *high)
{
	if(label->type != ev_float || !CO_IsImmediate(label->value1)
		|| (label->value2 && !CO_IsImmediate(label->value2)))
	{
		return false;
	}
	*low = G_FLOAT(label->value1->ofs);
	*high = label->value2 ? G_FLOAT(label->value2->ofs) : *low;
	return true;
}

static void CheckCaseOverlap(const caseInfo_t *label)
{
	const caseInfo_t *prev = label;
	float low, high, first, last;

	if(!LiteralRange(label, &low, &high))
	{
		return;
	}
	if(low > high)
	{
		MS_ParseWarningAt(label->line, "empty case range. Put the lower value first");
		return;
	}
	while(prev > CaseInfo && prev[-1].level == label->level)
	{
		prev--;
		if(LiteralRange(prev, &first, &last) && first <= last && low <= last && first <= high)
		{
			MS_ParseWarningAt(label->line, "%s (previous case on line %d). The first matching case wins",
				!prev->value2 && !label->value2 ? "duplicate case" : "overlapping case range",
				prev->line);
			return;
		}
	}
}

static void AddCase(etype_t type, def_t *value1, def_t *value2,
	qboolean isDefault, int line)
{
	if(CaseIndex == MAX_CASE)
	{
		MS_ParseError("case overflow");
	}
	CaseInfo[CaseIndex].level = ContextLevel;
	CaseInfo[CaseIndex].line = line;
	CaseInfo[CaseIndex].value1 = value1;
	CaseInfo[CaseIndex].value2 = value2;
	CaseInfo[CaseIndex].isDefault = isDefault;
	CaseInfo[CaseIndex].statement = numstatements;
	CaseInfo[CaseIndex].type = type;
	CheckCaseOverlap(&CaseInfo[CaseIndex]);
	CaseIndex++;
}

//==========================================================================
//
// GetCaseInfo
//
//==========================================================================

static int GetCaseInfo(caseInfo_t **info)
{
	int i;
	int count;

	i = CaseIndex;
	while(i > 0 && CaseInfo[i-1].level > ContextLevel)
	{
		i--;
	}
	*info = &CaseInfo[i];
	count = CaseIndex-i;
	CaseIndex = i;
	return count;
}

//==========================================================================
//
// ParseBreak
//
//==========================================================================

static void ParseBreak(void)
{
	LX_Require(";");
	AddBreak();
}

//==========================================================================
//
// AddBreak
//
//==========================================================================

static void AddBreak(void)
{
	if(BreakIndex == MAX_BREAK)
	{
		MS_ParseError("break overflow");
	}
	BreakInfo[BreakIndex].level = ContextLevel;
	BreakInfo[BreakIndex].patch = &statements[numstatements];
	CO_GenCode(&pr_opcodes[OP_GOTO], NULL, NULL);
	BreakIndex++;
}

//==========================================================================
//
// FixBreaks
//
//==========================================================================

static void FixBreaks(void)
{
	if(BreakIndex == 0)
	{
		return;
	}
	while(BreakInfo[BreakIndex-1].level > ContextLevel)
	{
		BreakIndex--;
		BreakInfo[BreakIndex].patch->a =
			&statements[numstatements]-BreakInfo[BreakIndex].patch;
		if(BreakIndex == 0)
		{
			return;
		}
	}
}

//==========================================================================
//
// ParseDefault
//
//==========================================================================

static void ParseDefault(void)
{
	LX_Require(":");
	AddCase(ev_void, NULL, NULL, true, lx_SourceLine);
}

//==========================================================================
//
// ParseContinue
//
//==========================================================================

static void ParseContinue(void)
{
	LX_Require(";");
	AddContinue();
}

//==========================================================================
//
// AddContinue
//
//==========================================================================

static void AddContinue(void)
{
	if(ContinueIndex == MAX_CONTINUE)
	{
		MS_ParseError("continue overflow");
	}
	ContinueInfo[ContinueIndex].level = LoopLevel;
	ContinueInfo[ContinueIndex].patch = &statements[numstatements];
	CO_GenCode(&pr_opcodes[OP_GOTO], NULL, NULL);
	ContinueIndex++;
}

//==========================================================================
//
// FixContinues
//
//==========================================================================

static void FixContinues(int statement)
{
	if(ContinueIndex == 0)
	{
		return;
	}
	while(ContinueInfo[ContinueIndex-1].level > LoopLevel)
	{
		ContinueIndex--;
		ContinueInfo[ContinueIndex].patch->a =
			&statements[statement]-ContinueInfo[ContinueIndex].patch;
		if(ContinueIndex == 0)
		{
			return;
		}
	}
}

//==========================================================================
//
// ParseThinktime
//
//==========================================================================

static void ParseThinktime(void)
{
	def_t *expr1;
	def_t *expr2;

	expr1 = EX_Expression(TOP_PRIORITY);
	LX_Require(":");
	expr2 = EX_Expression(TOP_PRIORITY);
	if(expr1->type->type != ev_entity || expr2->type->type != ev_float)
	{
		MS_ParseError("type mismatch for thinktime");
	}
	LX_Require(";");
	CO_GenCode(&pr_opcodes[OP_THINKTIME], expr1, expr2);
}
