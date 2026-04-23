from rich.console import Console
from rich.table import Table
from rich.panel import Panel
from rich import box

console = Console()


def print_meal_analysis(analysis: dict):
    """Formatea y muestra el análisis de una comida en la CLI."""
    console.print(Panel(
        f"[bold cyan]Comida detectada:[/] {analysis['meal_type'].upper()}\n"
        f"[bold]Input:[/] {analysis['raw_input']}",
        title="[bold green]Análisis de Comida[/]",
        border_style="green",
    ))

    # Tabla de alimentos detectados
    table = Table(title="Alimentos Detectados", box=box.ROUNDED)
    table.add_column("Alimento", style="cyan")
    table.add_column("Match", style="dim")
    table.add_column("Cantidad", justify="right")
    table.add_column("Kcal", justify="right", style="yellow")
    table.add_column("Prot", justify="right", style="green")
    table.add_column("Carbs", justify="right", style="blue")
    table.add_column("Grasas", justify="right", style="red")
    table.add_column("Conf.", justify="right")

    for item in analysis.get("items", []):
        table.add_row(
            item["name"],
            item["matched_food"],
            f"{item['quantity_g']:.0f}g",
            f"{item['calories']:.0f}",
            f"{item['protein']:.1f}g",
            f"{item['carbs']:.1f}g",
            f"{item['fat']:.1f}g",
            f"{item['confidence']:.0f}%",
        )

    console.print(table)

    # Totales
    console.print(f"\n[bold]TOTALES:[/] "
                  f"[yellow]{analysis['total_calories']:.0f} kcal[/] | "
                  f"[green]Prot: {analysis['total_protein']:.1f}g[/] | "
                  f"[blue]Carbs: {analysis['total_carbs']:.1f}g[/] | "
                  f"[red]Grasas: {analysis['total_fat']:.1f}g[/]")

    # Feedback
    console.print(Panel(
        f"[bold]{analysis['feedback']}[/]",
        title="Evaluación",
        border_style="yellow",
    ))

    # Recomendaciones
    if analysis.get("recommendations"):
        console.print("\n[bold magenta]Recomendaciones:[/]")
        for rec in analysis["recommendations"]:
            console.print(f"  • {rec}")

    # Progreso del día
    if prog := analysis.get("daily_progress"):
        console.print(
            f"\n[bold]Progreso del día:[/] "
            f"{prog['pct_calories']:.0f}% calorías | "
            f"{prog['pct_protein']:.0f}% proteína | "
            f"Restantes: {prog['remaining']:.0f} kcal"
        )


def print_daily_summary(summary: dict):
    console.print(Panel(
        f"[bold]{summary['user']}[/] — Objetivo: [cyan]{summary['goal']}[/]\n"
        f"Comidas registradas hoy: {summary['meals_logged']}",
        title="[bold]Resumen del Día[/]",
        border_style="blue",
    ))

    consumed = summary["consumed"]
    targets = summary["targets"]

    table = Table(box=box.SIMPLE)
    table.add_column("Nutriente")
    table.add_column("Consumido", justify="right")
    table.add_column("Objetivo", justify="right")
    table.add_column("%", justify="right")

    cal_pct = summary["pct_calories"]
    prot_pct = summary["pct_protein"]

    table.add_row("Calorías",  f"{consumed['calories']:.0f} kcal", f"{targets['daily_calories']:.0f} kcal",
                  f"[{'green' if 80 <= cal_pct <= 110 else 'red'}]{cal_pct}%[/]")
    table.add_row("Proteína",  f"{consumed['protein']:.1f}g", f"{targets['protein_g']:.1f}g",
                  f"[{'green' if prot_pct >= 80 else 'red'}]{prot_pct}%[/]")
    table.add_row("Carbs",     f"{consumed['carbs']:.1f}g", f"{targets['carbs_g']:.1f}g", "")
    table.add_row("Grasas",    f"{consumed['fat']:.1f}g", f"{targets['fat_g']:.1f}g", "")

    console.print(table)
    console.print(f"\n[bold]Estado:[/] {summary['status']}")

    if summary.get("recommendations"):
        console.print("\n[bold magenta]Recomendaciones:[/]")
        for rec in summary["recommendations"]:
            console.print(f"  • {rec}")
