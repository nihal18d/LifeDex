import json
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "data" / "lifedex.db"
SCHEMA_PATH = ROOT / "importer" / "schema.sql"


def rec(
    tid, parent_id, sci, en, kingdom, domain, lineage, summary,
    min_mm, max_mm, mass_min, mass_max, lifespan, speed, activity, repro,
    habitat_txt, diet_txt, era_txt, hab_mask, diet_mask, era_mask,
    extinct=0, status=None, ecology=None, **traits
):
    return (
        tid, parent_id, sci, en, "species", domain, lineage, summary, kingdom,
        min_mm, max_mm, mass_min, mass_max, lifespan, speed, activity, repro,
        habitat_txt, diet_txt, era_txt, hab_mask, diet_mask, era_mask,
        json.dumps(traits, ensure_ascii=False) if traits else None,
        extinct, status, ecology,
    )


TAXA = [
    rec(1, None, "Escherichia coli", "E. coli Bacterium", "Bacteria", "Bacteria",
        "Bacteria > Pseudomonadota > Gammaproteobacteria > Enterobacterales > Escherichia",
        "Rod-shaped gut bacterium; most strains are harmless and aid digestion.",
        0.001, 0.005, 1e-15, 5e-15, None, None, "Continuous", "Binary fission",
        "Mammalian lower intestine; wastewater", "Chemoheterotroph / facultative anaerobe", "Modern / Deep time",
        16, 8, 9, 0, None, "Maintains gut equilibrium and synthesizes vitamin K.", cell_type="prokaryote", gram="negative"),

    rec(2, 1, "Cyanobacteria", "Cyanobacteria", "Bacteria", "Bacteria",
        "Bacteria > Cyanobacteriota",
        "Photosynthetic bacteria that helped oxygenate Earth's atmosphere.",
        0.001, 0.06, None, None, None, None, "Diurnal", "Binary fission",
        "Oceans, lakes, damp soil, biological crusts", "Photoautotroph (oxygenic)", "Archean to Modern",
        7, 1, 15, 0, None, "Primary producers in aquatic food webs; endosymbiont origin of chloroplasts.", cell_type="prokaryote"),

    rec(3, None, "Erythrocyte (Human)", "Red Blood Cell", "Cell", "Eukarya",
        "Eukarya > Opisthokonta > Metazoa > Vertebrata > Homo sapiens (tissue)",
        "Flexible oxygen-carrying cell without a nucleus in vertebrates.",
        0.006, 0.008, 9e-14, 1.1e-13, 0.33, None, "Continuous", "Erythropoiesis (bone marrow)",
        "Vertebrate circulatory system", "Oxygen/CO2 transport (non-feeding)", "Modern",
        16, 1, 9, 0, None, "Biconcave shape maximizes surface area for hemoglobin diffusion.", cell_type="eukaryote_anucleate"),

    rec(4, 3, "Neuron (Human)", "Motor Neuron", "Cell", "Eukarya",
        "Eukarya > Opisthokonta > Metazoa > Vertebrata > Homo sapiens (tissue)",
        "Electrically excitable cell transmitting signals across nervous tissue.",
        0.02, 1000.0, None, None, 80.0, 432.0, "Continuous", "Post-mitotic (derived from stem cells)",
        "Central and peripheral nervous system", "Metabolic support via glia", "Modern",
        16, 1, 9, 0, None, "Axons can extend up to ~1 meter in adult humans.", system="nervous"),

    rec(5, 2, "Paramecium caudatum", "Paramecium", "Protist", "Eukarya",
        "Eukarya > SAR > Alveolata > Ciliophora > Paramecium",
        "Ciliated single-celled protist that sweeps bacteria into an oral groove.",
        0.15, 0.35, None, None, None, 2.5, "Continuous", "Binary fission / conjugation",
        "Freshwater ponds and slow streams", "Bacterivore", "Modern",
        2, 4, 9, 0, None, "Uses contractile vacuoles to regulate water balance.", locomotion="cilia"),

    rec(6, 2, "Quercus robur", "English Oak Tree", "Plant", "Eukarya",
        "Eukarya > Archaeplastida > Viridiplantae > Streptophyta > Fagales > Quercus",
        "Long-lived hardwood tree producing acorns and supporting rich forest webs.",
        15000, 40000, None, None, 500.0, None, "Seasonal", "Wind pollination; acorns",
        "Temperate broadleaf forests", "Photoautotroph", "Cenozoic / Modern",
        4, 1, 9, 0, "LC", "Keystone forest species hosting hundreds of insects, birds, and fungi.", lifespan_yr=500),

    rec(7, 6, "Sequoia sempervirens", "Coast Redwood", "Plant", "Eukarya",
        "Eukarya > Archaeplastida > Cupressaceae > Sequoia",
        "Tallest living trees on Earth, native to foggy Pacific coasts.",
        50000, 115000, None, None, 2000.0, None, "Seasonal", "Cones / basal sprouting",
        "Coastal temperate rainforests", "Photoautotroph", "Mesozoic-origin / Modern",
        12, 1, 9, 0, "EN", "Thick tannin-rich bark resists fire, fungi, and boring insects.", lifespan_yr=2000),

    rec(8, 6, "Nelumbo nucifera", "Sacred Lotus", "Plant", "Eukarya",
        "Eukarya > Archaeplastida > Proteales > Nelumbonaceae",
        "Aquatic perennial plant with water-repellent leaves and seed pods.",
        300, 1500, None, None, None, None, "Seasonal", "Insect pollination; long-lived seeds",
        "Warm freshwater lakes and wetlands", "Photoautotroph", "Cenozoic / Modern",
        2, 1, 9, 0, "LC", "Superhydrophobic cuticle causes droplets to roll off and self-clean.", notes="hydrophobic leaf"),

    rec(9, 5, "Amanita muscaria", "Fly Agaric Mushroom", "Fungus", "Eukarya",
        "Eukarya > Opisthokonta > Fungi > Basidiomycota > Agaricales > Amanita",
        "Red-and-white mycorrhizal fungus; toxic if eaten.",
        80, 300, None, None, None, None, "Autumnal fruiting", "Spores",
        "Temperate and boreal woodlands", "Mycorrhizal / saprotrophic", "Modern",
        4, 16, 9, 0, None, "Forms ectomycorrhizal sheaths around birch, pine, and oak roots.", toxicity="toxic"),

    rec(10, 9, "Saccharomyces cerevisiae", "Brewer's Yeast", "Fungus", "Eukarya",
        "Eukarya > Opisthokonta > Fungi > Ascomycota > Saccharomycetales",
        "Single-celled fungus used in fermentation and genetics.",
        0.005, 0.01, None, None, None, None, "Continuous", "Budding / sexual spores",
        "Fruit skins, tree sap, fermented substrates", "Saprotroph (fermentative)", "Modern",
        16, 16, 9, 0, None, "Model eukaryote for cell-cycle and metabolic research.", cell_type="eukaryote"),

    rec(11, 6, "Danaus plexippus", "Monarch Butterfly", "Invertebrate", "Eukarya",
        "Eukarya > Animalia > Arthropoda > Insecta > Lepidoptera > Danaus",
        "Migratory butterfly whose larvae feed on milkweed.",
        89, 105, 0.0003, 0.0007, 0.5, 20.0, "Diurnal", "Complete metamorphosis",
        "Meadows, gardens, migratory corridors", "Nectarivore (adult); folivore (larva)", "Modern",
        12, 2, 9, 0, "VU", "Sequesters cardenolides from milkweed for chemical defense.", migration="multi-generation"),

    rec(12, 11, "Apis mellifera", "Western Honeybee", "Invertebrate", "Eukarya",
        "Eukarya > Animalia > Arthropoda > Insecta > Hymenoptera > Apis",
        "Social pollinator producing honey and beeswax.",
        11, 20, 0.00008, 0.00015, 5.0, 24.0, "Diurnal", "Haplodiploid colony",
        "Temperate and subtropical habitats", "Nectarivore / palynivore", "Modern",
        12, 2, 9, 0, None, "Essential pollinator for wild flora and agricultural crops.", social="eusocial"),

    rec(13, 11, "Enteroctopus dofleini", "Giant Pacific Octopus", "Invertebrate", "Eukarya",
        "Eukarya > Animalia > Mollusca > Cephalopoda > Octopoda",
        "Intelligent cephalopod with three hearts and color-changing skin.",
        3000, 6000, 15.0, 71.0, 5.0, 40.0, "Crepuscular / Nocturnal", "Semelparous brooding",
        "Cold North Pacific rocky reefs", "Carnivore (crabs, bivalves, fish)", "Modern",
        1, 4, 9, 0, None, "Distributed nervous system with arms capable of tactile problem solving.", max_speed_kmh=40),

    rec(14, 13, "Architeuthis dux", "Giant Squid", "Invertebrate", "Eukarya",
        "Eukarya > Animalia > Mollusca > Cephalopoda > Architeuthidae",
        "Deep-sea cephalopod with dinner-plate-sized eyes.",
        8000, 13000, 150.0, 450.0, 5.0, 32.0, "Bathypelagic", "Pelagic spawning",
        "Deep oceans (300-1000+ m)", "Carnivore (deep-sea fish, squid)", "Modern",
        1, 4, 9, 0, "LC", "Primary prey of sperm whales; largest eyes in the animal kingdom.", zone="bathypelagic"),

    rec(15, 14, "Carcharodon carcharias", "Great White Shark", "Fish", "Eukarya",
        "Eukarya > Animalia > Chordata > Chondrichthyes > Lamniformes",
        "Apex macropredatory shark patrolling temperate oceans.",
        4000, 6400, 680.0, 2268.0, 70.0, 56.0, "Diurnal", "Ovoviviparous",
        "Coastal and offshore temperate seas", "Apex carnivore (marine mammals, fish)", "Modern",
        1, 4, 9, 0, "VU", "Regional endothermy warms muscles, eyes, and brain.", max_speed_kmh=56),

    rec(16, 15, "Rhincodon typus", "Whale Shark", "Fish", "Eukarya",
        "Eukarya > Animalia > Chordata > Chondrichthyes > Orectolobiformes",
        "Largest living fish; a slow-moving filter feeder.",
        5500, 18800, 9000.0, 21000.0, 100.0, 5.0, "Diurnal", "Ovoviviparous",
        "Tropical pelagic oceans", "Planktivore (filter feeder)", "Modern",
        1, 2, 9, 0, "EN", "Draws water across dermal denticle filter pads.", feeding="filter"),

    rec(17, 15, "Danio rerio", "Zebrafish", "Fish", "Eukarya",
        "Eukarya > Animalia > Chordata > Actinopterygii > Cypriniformes",
        "Small freshwater minnow widely used in vertebrate genetics.",
        30, 50, 0.0003, 0.001, 5.0, 12.0, "Diurnal", "External broadcast spawning",
        "South Asian rivers and rice paddies", "Omnivore (zooplankton, insects, algae)", "Modern",
        2, 8, 9, 0, "LC", "Transparent embryos enable live developmental imaging.", habitat_note="streams"),

    rec(18, 17, "Dendrobates tinctorius", "Dyeing Poison Dart Frog", "Amphibian", "Eukarya",
        "Eukarya > Animalia > Chordata > Amphibia > Anura > Dendrobatidae",
        "Brightly colored tropical frog with alkaloid skin defenses.",
        35, 50, 0.003, 0.008, 10.0, 4.0, "Diurnal", "Tadpole transport",
        "Guiana Shield rainforest floors", "Insectivore (ants, mites)", "Modern",
        4, 4, 9, 0, "LC", "Warning coloration signals dietary alkaloids.", aposematism=True),

    rec(19, 18, "Ophiophagus hannah", "King Cobra", "Reptile", "Eukarya",
        "Eukarya > Animalia > Chordata > Reptilia > Squamata > Elapidae",
        "Longest venomous snake, specializing in eating other snakes.",
        3000, 5600, 6.0, 12.0, 20.0, 10.0, "Diurnal", "Nest-building oviparity",
        "South and Southeast Asian forests", "Ophiophagous carnivore", "Modern",
        4, 4, 9, 0, "VU", "Only snake species that constructs an elevated leaf nest.", venom="neurotoxic"),

    rec(20, 19, "Chelonia mydas", "Green Sea Turtle", "Reptile", "Eukarya",
        "Eukarya > Animalia > Chordata > Reptilia > Testudines > Cheloniidae",
        "Herbivorous marine turtle as an adult; migrates across oceans.",
        800, 1500, 110.0, 190.0, 80.0, 35.0, "Diurnal / Crepuscular", "Beach nesting oviparity",
        "Tropical seagrass beds and coral reefs", "Herbivore (seagrass, algae)", "Modern",
        1, 2, 9, 0, "EN", "Grazing maintains healthy seagrass meadows.", migration="transoceanic"),

    rec(21, 19, "Varanus komodoensis", "Komodo Dragon", "Reptile", "Eukarya",
        "Eukarya > Animalia > Chordata > Reptilia > Squamata > Varanidae",
        "Largest living lizard, native to Indonesian islands.",
        2000, 3130, 70.0, 166.0, 30.0, 20.0, "Diurnal", "Oviparity",
        "Savanna and dry monsoon forests", "Apex carnivore / scavenger", "Modern",
        4, 4, 9, 0, "EN", "Uses serrated teeth and venom glands to subdue large prey.", bite="venom+mechanical"),

    rec(22, 19, "Crocodylus porosus", "Saltwater Crocodile", "Reptile", "Eukarya",
        "Eukarya > Animalia > Chordata > Reptilia > Crocodilia > Crocodylidae",
        "Largest living reptile, inhabiting estuaries and coasts.",
        3500, 6300, 400.0, 1075.0, 70.0, 29.0, "Diurnal / Nocturnal", "Mound-nest oviparity",
        "Mangroves, estuaries, Indo-Pacific coasts", "Apex carnivore", "Modern",
        3, 4, 9, 0, "LC", "Salt glands allow long coastal voyages.", bite_psi=3700),

    rec(23, 22, "Haliaeetus leucocephalus", "Bald Eagle", "Bird", "Eukarya",
        "Eukarya > Animalia > Chordata > Reptilia > Theropoda > Aves > Accipitridae",
        "Sea eagle specializing in fish and coastal carrion.",
        700, 1020, 3.0, 6.3, 28.0, 70.0, "Diurnal", "Monogamous stick nests",
        "North American coasts, lakes, rivers", "Piscivore / scavenger", "Modern",
        13, 12, 9, 0, "LC", "Strong talons adapted for snatching slippery fish.", wingspan_m=2.3),

    rec(24, 23, "Falco peregrinus", "Peregrine Falcon", "Bird", "Eukarya",
        "Eukarya > Animalia > Chordata > Reptilia > Theropoda > Aves > Falconidae",
        "Fastest diving animal, hunting birds mid-air.",
        340, 580, 0.5, 1.5, 15.0, 389.0, "Diurnal", "Cliff-ledge nesting",
        "Cliffs, tundra, urban skylines worldwide", "Avian carnivore", "Modern",
        12, 4, 9, 0, "LC", "Baffles in nostrils regulate airflow during high-speed stoops.", dive_kmh=389),

    rec(25, 23, "Aptenodytes forsteri", "Emperor Penguin", "Bird", "Eukarya",
        "Eukarya > Animalia > Chordata > Reptilia > Theropoda > Aves > Spheniscidae",
        "Flightless Antarctic diver enduring extreme polar cold.",
        1100, 1300, 22.0, 45.0, 20.0, 14.0, "Diurnal", "Winter sea-ice incubation",
        "Antarctic pack ice and Southern Ocean", "Piscivore (fish, krill, squid)", "Modern",
        1, 4, 9, 0, "NT", "Huddling colonies cycle warmth in sub-zero gales.", dive_depth_m=500),

    rec(26, 23, "Struthio camelus", "Common Ostrich", "Bird", "Eukarya",
        "Eukarya > Animalia > Chordata > Reptilia > Theropoda > Aves > Struthionidae",
        "Largest living bird; flightless runner of African savannas.",
        1800, 2750, 90.0, 155.0, 45.0, 70.0, "Diurnal", "Communal nests",
        "African savannas and arid plains", "Omnivore (plants, seeds, insects)", "Modern",
        4, 8, 9, 0, "LC", "Two-toed feet maximize stride efficiency.", run_kmh=70),

    rec(27, 23, "Corvus corax", "Common Raven", "Bird", "Eukarya",
        "Eukarya > Animalia > Chordata > Reptilia > Theropoda > Aves > Corvidae",
        "Highly intelligent corvid with complex vocal and tool behaviors.",
        540, 670, 0.7, 1.6, 21.0, 70.0, "Diurnal", "Monogamous territorial pairs",
        "Boreal forests, mountains, coasts", "Omnivore / scavenger", "Modern",
        12, 8, 9, 0, "LC", "Caches food and demonstrates social play and mimicry.", cognition="high"),

    rec(28, 22, "Panthera tigris", "Bengal Tiger", "Mammal", "Eukarya",
        "Eukarya > Animalia > Chordata > Synapsida > Mammalia > Carnivora > Felidae",
        "Solitary striped big cat of South Asia.",
        2400, 3200, 140.0, 260.0, 18.0, 65.0, "Crepuscular / Nocturnal", "Viviparous",
        "Mangroves, tropical & subtropical forests", "Carnivore (deer, wild boar)", "Modern",
        4, 4, 9, 0, "EN", "Unique stripe patterns aid camouflage in tall grass.", max_mass_kg=260),

    rec(29, 28, "Panthera leo", "African Lion", "Mammal", "Eukarya",
        "Eukarya > Animalia > Chordata > Synapsida > Mammalia > Carnivora > Felidae",
        "Social big cat living in prides across savanna and scrub.",
        1700, 2500, 120.0, 250.0, 16.0, 80.0, "Crepuscular / Nocturnal", "Viviparous",
        "Sub-Saharan savannas and grasslands", "Carnivore (ungulates)", "Modern",
        4, 4, 9, 0, "VU", "Coordinated pride hunting enables taking large prey.", social="pride"),

    rec(30, 28, "Acinonyx jubatus", "Cheetah", "Mammal", "Eukarya",
        "Eukarya > Animalia > Chordata > Synapsida > Mammalia > Carnivora > Felidae",
        "Sprint-adapted cat capable of bursts over 100 km/h.",
        1100, 1500, 34.0, 65.0, 12.0, 112.0, "Diurnal", "Viviparous",
        "Open savannas and arid grasslands", "Carnivore (gazelles, hares)", "Modern",
        4, 4, 9, 0, "VU", "Semi-retractable claws and flexible spine enable rapid acceleration.", sprint_kmh=112),

    rec(31, 28, "Balaenoptera musculus", "Blue Whale", "Mammal", "Eukarya",
        "Eukarya > Animalia > Chordata > Synapsida > Mammalia > Cetacea > Balaenopteridae",
        "Largest known animal; krill-filtering baleen whale.",
        22000, 30000, 100000.0, 190000.0, 90.0, 50.0, "Continuous", "Viviparous",
        "All major oceans (polar feeding, tropical breeding)", "Planktivore (krill)", "Modern",
        1, 4, 9, 0, "EN", "Lunge feeding engulfs huge volumes of krill-laden water.", max_mass_kg=190000),

    rec(32, 31, "Orcinus orca", "Orca", "Mammal", "Eukarya",
        "Eukarya > Animalia > Chordata > Synapsida > Mammalia > Cetacea > Delphinidae",
        "Apex oceanic dolphin with culturally distinct ecotypes.",
        5000, 9500, 2600.0, 6000.0, 80.0, 56.0, "Diurnal", "Viviparous",
        "Global oceans (coastal to pelagic)", "Apex carnivore (fish, seals, cetaceans)", "Modern",
        1, 4, 9, 0, None, "Matrilineal pods transmit specialized hunting traditions.", social="matrilineal"),

    rec(33, 28, "Loxodonta africana", "African Bush Elephant", "Mammal", "Eukarya",
        "Eukarya > Animalia > Chordata > Synapsida > Mammalia > Proboscidea > Elephantidae",
        "Largest land animal, shaping savannas as an ecosystem engineer.",
        6000, 7500, 4000.0, 6000.0, 70.0, 40.0, "Diurnal / Nocturnal", "Viviparous",
        "Savannas, woodlands, deserts", "Herbivore (grasses, bark, browse)", "Modern",
        4, 2, 9, 0, "EN", "Opens woodland canopies and disperses seeds over long distances.", max_mass_kg=6000),

    rec(34, 28, "Desmodus rotundus", "Common Vampire Bat", "Mammal", "Eukarya",
        "Eukarya > Animalia > Chordata > Synapsida > Mammalia > Chiroptera",
        "Neotropical bat feeding on blood; shares food with roostmates.",
        70, 90, 0.025, 0.045, 18.0, 24.0, "Nocturnal", "Viviparous",
        "Caves and hollow trees in Americas", "Hematophage", "Modern",
        12, 4, 9, 0, "LC", "Reciprocal food regurgitation builds social bonds.", diet_note="hematophagy"),

    rec(35, 28, "Ornithorhynchus anatinus", "Platypus", "Mammal", "Eukarya",
        "Eukarya > Animalia > Chordata > Synapsida > Mammalia > Monotremata",
        "Egg-laying monotreme with electroreceptive bill and venomous spurs.",
        400, 600, 0.7, 2.4, 17.0, 12.0, "Crepuscular / Nocturnal", "Oviparous (monotreme)",
        "Eastern Australian freshwater rivers", "Carnivore (benthic invertebrates)", "Modern",
        2, 4, 9, 0, "NT", "Closes eyes and ears underwater while sensing electric fields.", clade="Monotremata"),

    rec(36, 28, "Homo sapiens", "Human", "Mammal", "Eukarya",
        "Eukarya > Animalia > Chordata > Synapsida > Mammalia > Primates > Hominidae",
        "Bipedal primate with symbolic language and global ecological reach.",
        1400, 2100, 45.0, 110.0, 80.0, 44.0, "Diurnal", "Viviparous",
        "Global terrestrial environments", "Omnivore", "Late Pleistocene / Modern",
        12, 8, 9, 0, "LC", "Cumulative culture and technology reshape ecosystems globally.", systems=["nervous", "circulatory", "musculoskeletal"]),

    rec(37, 22, "Tyrannosaurus rex", "Tyrannosaurus rex", "Dinosaur", "Eukarya",
        "Eukarya > Animalia > Chordata > Reptilia > Archosauria > Theropoda > Tyrannosauridae",
        "Massive Late Cretaceous theropod with bone-crushing bite force.",
        11000, 13000, 5000.0, 9500.0, 30.0, 25.0, "Diurnal", "Oviparous",
        "Floodplains and coastal forests (Western N. America)", "Carnivore / scavenger", "Late Cretaceous (68-66 Ma)",
        4, 12, 4, 1, None, "Stereoscopic vision and robust dentition suited for large hadrosaurs/ceratopsids.", period="Late Cretaceous", region="North America"),

    rec(38, 37, "Velociraptor mongoliensis", "Velociraptor", "Dinosaur", "Eukarya",
        "Eukarya > Animalia > Chordata > Reptilia > Archosauria > Theropoda > Dromaeosauridae",
        "Agile feathered dromaeosaurid from Late Cretaceous Asia.",
        1800, 2100, 15.0, 20.0, None, 40.0, "Diurnal / Crepuscular", "Oviparous",
        "Arid dunes and basins (Mongolia, China)", "Carnivore", "Late Cretaceous (75-71 Ma)",
        4, 4, 4, 1, None, "Wing quill knobs indicate pennaceous feathers.", period="Late Cretaceous", region="Mongolia"),

    rec(39, 22, "Triceratops horridus", "Triceratops", "Dinosaur", "Eukarya",
        "Eukarya > Animalia > Chordata > Reptilia > Archosauria > Ornithischia > Ceratopsidae",
        "Three-horned herbivorous ceratopsid of the Late Cretaceous.",
        7900, 9000, 6000.0, 12000.0, None, 25.0, "Diurnal", "Oviparous",
        "Subtropical plains (North America)", "Herbivore (ferns, cycads, angiosperms)", "Late Cretaceous (68-66 Ma)",
        4, 2, 4, 1, None, "Horns and frill served defense and display.", period="Late Cretaceous", region="North America"),

    rec(40, 39, "Brachiosaurus altithorax", "Brachiosaurus", "Dinosaur", "Eukarya",
        "Eukarya > Animalia > Chordata > Reptilia > Archosauria > Sauropodomorpha",
        "Long-necked sauropod from the Late Jurassic.",
        18000, 22000, 28000.0, 56000.0, None, 15.0, "Diurnal", "Oviparous",
        "Conifer woodlands (North America)", "High-browsing herbivore", "Late Jurassic (154-150 Ma)",
        4, 2, 4, 1, None, "Forelimbs longer than hindlimbs elevated the shoulder girdle.", period="Late Jurassic", region="North America"),

    rec(41, 39, "Stegosaurus stenops", "Stegosaurus", "Dinosaur", "Eukarya",
        "Eukarya > Animalia > Chordata > Reptilia > Archosauria > Thyreophora",
        "Plated, spiked ornithischian dinosaur of the Late Jurassic.",
        7000, 9000, 3100.0, 5000.0, None, 18.0, "Diurnal", "Oviparous",
        "Floodplains and fern prairies (North America)", "Low-browsing herbivore", "Late Jurassic (155-150 Ma)",
        4, 2, 4, 1, None, "Thagomizer tail spikes defended against allosaurs.", period="Late Jurassic", region="North America"),

    rec(42, 37, "Archaeopteryx lithographica", "Archaeopteryx", "Dinosaur", "Eukarya",
        "Eukarya > Animalia > Chordata > Reptilia > Theropoda > Avialae",
        "Feathered Late Jurassic theropod bridging dinosaurs and birds.",
        500, 700, 0.8, 1.0, None, None, "Diurnal", "Oviparous",
        "Lagoonal islands and scrub (Germany)", "Insectivore / small vertebrate carnivore", "Late Jurassic (150 Ma)",
        12, 4, 4, 1, None, "Retains teeth and bony tail alongside asymmetrical flight feathers.", period="Late Jurassic", region="Germany"),

    rec(43, 33, "Mammuthus primigenius", "Woolly Mammoth", "Mammal", "Eukarya",
        "Eukarya > Animalia > Chordata > Synapsida > Mammalia > Proboscidea > Elephantidae",
        "Cold-adapted proboscidean of the Pleistocene.",
        2800, 3700, 4000.0, 6000.0, 60.0, 40.0, "Diurnal", "Viviparous",
        "Mammoth steppe (Eurasia & North America)", "Grazer (grasses, sedges)", "Pleistocene / Holocene relict",
        4, 2, 8, 1, None, "Dense undercoat and curved tusks suited glacial steppes.", period="Pleistocene", region="Eurasia/N. America"),

    rec(44, 15, "Otodus megalodon", "Megalodon", "Fish", "Eukarya",
        "Eukarya > Animalia > Chordata > Chondrichthyes > Otodontidae",
        "Giant extinct macropredatory mackerel shark.",
        14000, 20000, 30000.0, 65000.0, None, 18.0, "Diurnal", "Ovoviviparous",
        "Warm coastal and pelagic oceans", "Apex carnivore (whales, pinnipeds)", "Miocene - Pliocene",
        1, 4, 12, 1, None, "Serrated triangular teeth up to ~17 cm.", period="Neogene", region="Global oceans"),

    rec(45, 15, "Dunkleosteus terrelli", "Dunkleosteus", "Fish", "Eukarya",
        "Eukarya > Animalia > Chordata > Placodermi > Dunkleosteidae",
        "Armored Devonian placoderm apex predator.",
        4000, 6000, 1000.0, 2000.0, None, None, "Diurnal", "Internal fertilization",
        "Shallow marine seas (North America & Europe)", "Apex carnivore", "Late Devonian (382-358 Ma)",
        1, 4, 2, 1, None, "Self-sharpening bony jaw plates replaced teeth.", period="Late Devonian", region="North America/Europe"),
]

# (source_id, target_id, rel_type, strength, notes)
INTERACTIONS = [
    (1, 36, 4, 3, "Commensal/mutualistic gut microbiome partner"),
    (36, 1, 5, 2, "Host organism for enteric bacteria"),
    (6, 9, 4, 3, "Ectomycorrhizal root nutrient exchange"),
    (6, 11, 4, 2, "Forest canopy & nectar corridor"),
    (12, 6, 4, 3, "Pollination mutualism"),
    (15, 16, 3, 1, "Occasional scavenging on stranded/weakened rays/sharks"),
    (15, 20, 2, 2, "Predates juvenile/subadult sea turtles"),
    (15, 31, 3, 2, "Feeds on floating whale carcasses"),
    (19, 21, 2, 1, "Ecological overlap/competition"),
    (22, 20, 2, 2, "Estuarine/coastal predation"),
    (23, 15, 3, 1, "Scavenges coastal marine carrion"),
    (24, 27, 2, 2, "Aerial pursuit predator"),
    (25, 15, 1, 3, "Preyed upon by marine apex predators"),
    (28, 36, 2, 1, "Rare conflict in overlapping habitats"),
    (29, 33, 2, 2, "Pride hunting of calves/vulnerable adults"),
    (30, 26, 1, 2, "Savanna prey/predator dynamic"),
    (32, 31, 2, 2, "Pod attacks on calves"),
    (32, 15, 2, 3, "Predates great whites in documented encounters"),
    (37, 39, 2, 3, "Primary Late Cretaceous predator-prey pair"),
    (37, 39, 3, 2, "Scavenging opportunity"),
    (38, 39, 2, 1, "Opportunistic hunting of juveniles"),
    (44, 31, 2, 3, "Ancient cetacean apex predator"),
    (45, 15, 2, 2, "Devonian-to-modern apex guild analog"),
]

FACTS = [
    (36, "anatomy", "brain_volume_cm3", "~1350 cm3 average adult"),
    (36, "genetics", "chromosome_pairs", "23 pairs (diploid)"),
    (31, "physiology", "heart_mass_kg", "~180 kg"),
    (37, "paleontology", "bite_force_n", "Up to ~35,000-57,000 N (estimated)"),
    (24, "biomechanics", "dive_record_kmh", "389 km/h stoop"),
    (6, "ecology", "associated_species", "500+ associated organisms"),
]


def main() -> None:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    if DB_PATH.exists():
        DB_PATH.unlink()

    conn = sqlite3.connect(DB_PATH)
    try:
        conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
        conn.executemany(
            """
            INSERT INTO taxa (
                id, parent_id, scientific_name, common_name_en, taxon_rank, domain_name, lineage_path,
                plain_summary, kingdom_group, size_min_mm, size_max_mm, mass_kg_min, mass_kg_max,
                lifespan_years, top_speed_kmh, activity_cycle, reproduction_mode,
                habitat_summary, diet_summary, era_label, habitat_mask, diet_mask, era_mask,
                ext_traits, is_extinct, conservation_status, notes_ecology
            ) VALUES (
                ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
            )
            """,
            TAXA,
        )
        conn.executemany(
            "INSERT INTO interactions (source_id, target_id, rel_type, strength, notes) VALUES (?, ?, ?, ?, ?)",
            INTERACTIONS,
        )
        conn.executemany(
            "INSERT INTO taxon_facts (taxon_id, category, fact_key, fact_value) VALUES (?, ?, ?, ?)",
            FACTS,
        )
        conn.execute(
            "INSERT INTO import_batches (source, query_params, imported_count) VALUES (?, ?, ?)",
            ("seed", "rich_45", len(TAXA)),
        )
        conn.execute("INSERT INTO taxa_fts(taxa_fts) VALUES('rebuild')")
        conn.commit()
        conn.execute("VACUUM")
        print(f"Seeded {len(TAXA)} taxa, {len(INTERACTIONS)} interactions, {len(FACTS)} facts -> {DB_PATH}")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
