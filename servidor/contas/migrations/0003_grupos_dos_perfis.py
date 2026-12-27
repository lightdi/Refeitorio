from django.db import migrations

# Nomes escritos aqui, e não importados: a migração não muda se o código mudar.
GRUPOS = ["Cardápio", "Alunos"]


def criar_grupos(apps, schema_editor):
    grupos = apps.get_model("auth", "Group").objects.using(
        schema_editor.connection.alias
    )
    for nome in GRUPOS:
        grupos.get_or_create(name=nome)


class Migration(migrations.Migration):
    dependencies = [
        ("auth", "0012_alter_user_first_name_max_length"),
        ("contas", "0002_usuario_deve_trocar_senha"),
    ]

    operations = [
        # A volta não apaga os grupos: já pode haver pessoas neles.
        migrations.RunPython(criar_grupos, migrations.RunPython.noop),
    ]
